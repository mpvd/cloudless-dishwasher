# cloudless-dishwasher

**Control your Home Connect dishwasher (Siemens, Bosch, Neff, Gaggenau) from a small web page in your own network,
without the cloud and without the vendor app.**
You log in to Home Connect only once to fetch your dishwasher's local key. After that, everything runs in
your LAN, and you can block the dishwasher from the internet if you like.

* 🍽️ **Every program and option your machine has:** the page reads them from the dishwasher itself. You get start,
  stop and power, delayed start, remaining time and progress.
* 🧂 **Warnings at a glance:** salt, rinse aid, machine care, filter, water supply and drain.
* ⚙️ **Device settings** such as water hardness, rinse aid level and remote start, with explanations.
* 📱 **Works on a phone.** Add it to your home screen and it behaves like an app. Shown in English or German, following
  your browser's language.
* 🔒 **Local only:** a WebSocket over TLS-PSK straight to the dishwasher, with no account, tracking or cloud round trip.
* 📦 One small Docker container (Python, no database). Runs on a Raspberry Pi, NAS or PC.

![The web page on a phone](docs/screenshot.png)

## Compatibility

Tested with a **Siemens SN65ZX07CE** (Home Connect, Wi-Fi). It should work with any Home Connect **dishwasher** that
offers local control on port 443 (TLS). That covers current Siemens, Bosch, Neff and Gaggenau models. Washing machines,
ovens and other appliances are not supported by this page. Did it work with your model? Please open an issue so it can be
added to the list.

## Quick start

You need a Linux computer that is always on (Raspberry Pi, NAS or mini PC) with
[Docker and the Compose plugin](https://docs.docker.com/engine/install/). The dishwasher must already be connected to
your Wi-Fi and paired with your Home Connect account (once, with the official app).

```bash
mkdir cloudless-dishwasher && cd cloudless-dishwasher
curl -fsSLO https://raw.githubusercontent.com/mpvd/cloudless-dishwasher/main/docker-compose.yml
curl -fsSL https://raw.githubusercontent.com/mpvd/cloudless-dishwasher/main/.env.example -o .env
mkdir data         # must be writable for user 1000 (the container user); otherwise: chown 1000:1000 data
nano .env          # DEVICE_HOST = IP address of your dishwasher (see your router)
docker compose up -d
```

Open `http://<ip-of-your-computer>:8080`.

### One-time setup: fetch the dishwasher key

The dishwasher only talks to clients that know its secret key. Home Connect hands out that key once, after you log in.
The setup page walks you through it:

![The setup page](docs/setup.png)

1. Use a **desktop** browser (Chrome or Firefox), not a phone.
2. Click **Open login page**. In the new tab, press **F12** and open the **Console** tab *before* you sign in with your
   Home Connect / SingleKey ID account.
3. After you sign in, the browser tries to open an address that starts with `hcauth://auth/prod?code=…` and fails.
   That is expected. A red line (`Failed to launch 'hcauth://…'`) appears in the console. Right-click it → **Copy message**.
   (Not there? Look in the **Network** tab for the request that starts with `hcauth://`.)
4. Paste it into the field on the setup page (the whole line is fine) and click **Fetch key**.

The code is valid for a few minutes and only once. If it fails, click **Open login page** and try again.

The key and the dishwasher's feature profile are saved to `./data`. From now on, the container talks to the
dishwasher directly. You never have to log in again, unless you reset the dishwasher's network settings.

## Security

* **The web page has no login.** Anyone in your network can start or stop the dishwasher. Do not expose it to the
  internet (no port forwarding). Use a VPN if you want access from outside.
* **`./data` holds your dishwasher's key.** Do not share it or commit it anywhere. Whoever has it can control the
  machine from inside your network.
* Your Home Connect password never reaches this container. Only the login code goes to Home Connect, once, to fetch
  the key.

## Optional: block the dishwasher from the internet

Once the setup is done, you can block the dishwasher's internet access in your router. The web page keeps working.
The official app will then only work at home, and firmware updates stop. In the device settings, *Connection to the
manufacturer cloud* controls whether the dishwasher tries to reach the cloud at all.

## Troubleshooting

* **"Not connected":** Check `DEVICE_HOST` and that the computer can reach the dishwasher (`ping`). After a power cut or a
  router restart, the dishwasher needs a moment to rejoin the Wi-Fi. The page reconnects by itself.
* **The connection drops every second:** Another program uses the same device ID (for example a second copy of this
  container, or a script based on hcpy). Every client needs its own ID. Set `HC_DEVICE_ID` to any 8 hex characters.
* **Times look wrong or "frozen":** Without a cloud connection, the dishwasher's clock can drift by hours. The page
  shows durations, which stay correct. Absolute times from the machine may be off.
* **Running Docker with macvlan:** The host itself cannot reach a macvlan container. Test from another device.
* Logs: `docker compose logs -f`. Every action (power, start, stop, setting) is logged with a timestamp.

## How it works

Home Connect appliances with TLS accept a WebSocket on port 443, secured with TLS-PSK (identity `HCCOM_Local_App`).
The pre-shared key and an XML description of all programs, options and settings come from the Home Connect cloud,
fetched once via the same OAuth login (with PKCE) the official app uses. Python 3.13+ supports TLS-PSK natively, so the
container needs no patched OpenSSL. The code is three files: `hc.py` (login and protocol), `app.py` (small HTTP server)
and `public/index.html` (the page).

## Credits

The protocol was reverse-engineered by [hcpy](https://github.com/hcpy2-0/hcpy) (MIT, Trammell Hudson and
contributors). This project is a compact reimplementation for dishwashers, with its own web interface. See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Disclaimer

Not affiliated with, endorsed by or supported by BSH Hausgeräte GmbH, Home Connect, Siemens, Bosch, Neff or Gaggenau.
All trademarks belong to their owners. Use at your own risk.

## License

[GPL-3.0-or-later](LICENSE). © 2026 mpvd

---

<!--
GitHub "About" (enter in the browser, not part of the README):

Description:
Local web control for Home Connect dishwashers (Siemens, Bosch, Neff, Gaggenau). No cloud, no vendor app, one Docker container.

Topics:
home-connect, dishwasher, siemens, bosch, local-control, no-cloud, self-hosted, docker, home-automation, tls-psk
-->
