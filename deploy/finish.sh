#!/usr/bin/env bash
# Finishes the VNC/remote-display setup on the server (run as root).
set -euo pipefail

cat > /etc/systemd/system/order_platform.service <<'UNIT'
[Unit]
Description=Order Platform (gunicorn)
After=network.target postgresql.service xvfb.service
Wants=xvfb.service

[Service]
User=orderplatform
Group=www-data
WorkingDirectory=/srv/order_platform
RuntimeDirectory=order_platform
Environment=DISPLAY=:99
Environment=HOME=/srv/order_platform
Environment=DELIVERY_HEADLESS=0
Environment=DELIVERY_CHANNEL=chrome
Environment=DELIVERY_PROFILES_DIR=/srv/order_platform/profiles
Environment=DELIVERY_UA_MAJOR=159
ExecStart=/srv/order_platform/venv/bin/gunicorn config.wsgi:application --workers 1 --worker-class gthread --threads 8 --timeout 300 --graceful-timeout 30 --bind unix:/run/order_platform/gunicorn.sock
Restart=always

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/systemd/system/x11vnc.service <<'UNIT'
[Unit]
Description=x11vnc for Order Platform
After=xvfb.service
Requires=xvfb.service

[Service]
ExecStart=/usr/bin/x11vnc -display :99 -forever -shared -rfbauth /root/.vnc/passwd -rfbport 5900 -localhost -noxdamage
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/systemd/system/websockify.service <<'UNIT'
[Unit]
Description=noVNC websockify
After=x11vnc.service
Requires=x11vnc.service

[Service]
ExecStart=/usr/bin/websockify --web /usr/share/novnc 127.0.0.1:6080 127.0.0.1:5900
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now xvfb x11vnc websockify

VNC_HTTP_PASS="$(python3 -c 'import secrets;print(secrets.token_urlsafe(9))')"
printf 'admin:%s\n' "$(openssl passwd -apr1 "$VNC_HTTP_PASS")" > /etc/nginx/.vnc_htpasswd
chmod 640 /etc/nginx/.vnc_htpasswd
chown root:www-data /etc/nginx/.vnc_htpasswd

python3 - <<'PY'
from pathlib import Path
p = Path("/etc/nginx/sites-available/order_platform_domain")
s = p.read_text()
if "location /vnc/" not in s:
    block = """    location /vnc/ {
        auth_basic "VNC";
        auth_basic_user_file /etc/nginx/.vnc_htpasswd;
        proxy_pass http://127.0.0.1:6080/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
    }

"""
    p.write_text(s.replace("    location / {", block + "    location / {", 1))
    print("vnc location added")
else:
    print("already present")
PY

nginx -t
systemctl reload nginx
systemctl restart order_platform
sleep 5

echo "VNC LOGIN: admin / $VNC_HTTP_PASS"
ss -ltnp | grep -E "5900|6080" || true
systemctl is-active xvfb x11vnc websockify order_platform
curl -sS -o /dev/null -w "site=%{http_code}\n" https://orderplatform.sameermart.com/
curl -sS -o /dev/null -w "delivery=%{http_code}\n" https://orderplatform.sameermart.com/delivery/
curl -sS -o /dev/null -w "vnc=%{http_code}\n" -u "admin:$VNC_HTTP_PASS" https://orderplatform.sameermart.com/vnc/vnc.html
