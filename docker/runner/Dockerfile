FROM debian:trixie-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl gnupg xz-utils bzip2 unzip zstd file procps locales tini \
    xvfb openbox xdotool xclip xterm x11-utils x11-xserver-utils wmctrl scrot dbus-x11 gnome-keyring libsecret-1-0 libsecret-tools \
    python3 python3-venv python3-pip apache2 libapache2-mod-php php-cli php-pgsql php-mysql php-sqlite3 chromium \
    mesa-vulkan-drivers libgl1-mesa-dri libgl1 libegl1 libvulkan1 libxkbcommon0 libxkbcommon-x11-0 \
    libgtk-3-0t64 libwebkit2gtk-4.1-0 libayatana-appindicator3-1 libnss3 libasound2t64 libnotify4 libxss1 libxtst6 libgbm1 libsoup-3.0-0 \
    fonts-dejavu fonts-liberation fonts-noto-core fontconfig libpq5 libmariadb3 libsybdb5 libqt6pas6 default-jre libgee-0.8-2 libgtksourceview-3.0-1 libjson-glib-1.0-0 poppler-utils tesseract-ocr librsvg2-common fonts-droid-fallback tesseract-ocr-eng \
 && sed -i 's/# en_US.UTF-8/en_US.UTF-8/' /etc/locale.gen && locale-gen && rm -rf /var/lib/apt/lists/*
ENV LANG=en_US.UTF-8 LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 PYTHONUNBUFFERED=1 NO_AT_BRIDGE=1 USER=bench LOGNAME=bench
COPY requirements.txt /tmp/requirements.txt
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt
ENV PATH=/opt/venv/bin:$PATH
RUN useradd -m -s /bin/bash bench && mkdir -p /opt/tools && chown bench /opt/tools
COPY docker/runner/entrypoint.sh /entrypoint.sh
COPY docker/runner/openbox.xml /etc/xdg/openbox/rc.xml
RUN chmod +x /entrypoint.sh
USER bench
WORKDIR /bench
ENTRYPOINT ["/usr/bin/tini", "-g", "--", "/entrypoint.sh"]
CMD ["sleep", "infinity"]
