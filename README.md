# EcoFlow Local

100% local Wi-Fi control for EcoFlow DELTA 2 (and compatible JSON MQTT 5.0 EcoFlow power stations) **without the EcoFlow cloud** and **without Bluetooth**.

Available both as a **standalone Home Assistant HACS integration** (embedded pure-Python TLS MQTT 5.0 broker — no external Mosquitto or Docker required) and as a **Docker Compose MQTT bridge** (with Home Assistant MQTT Discovery).

## How it works

EcoFlow DELTA 2 units connect over Wi-Fi using **MQTT 5.0 over TLS** to `mqtt-e.ecoflow.com:8883` (or regional equivalent) and send plain JSON payloads (`/sys/<product_type>/<sn>/thing/property/post`, `/set`, `/set_reply`). On tested firmware (Wi-Fi `1.0.6.113`, PD `1.2.1.87`), the unit does **not** verify the server CA certificate and accepts a self-signed certificate for `*.ecoflow.com`.

By redirecting TCP port `8883` from the EcoFlow unit to your Home Assistant host (and blocking its WAN access on your router), you get full local real-time telemetry and bidirectional control over Wi-Fi with zero cloud dependency and zero Bluetooth dongles/proxies.

> **Note:** Future EcoFlow firmware updates could enable strict TLS CA validation. Blocking WAN access prevents silent OTA updates and keeps local control working.

## Supported Entities (DELTA 2)

- **Sensors (36):** Combined & Main Battery Level (%), Battery Health (SOH), Cycles, Total/AC/Solar/DC/USB-A/USB-QC/Type-C Power (W), AC In/Out Voltage (V), Solar Voltage & Current, Charge/Discharge Remaining Time, Battery & Inverter Temperatures, Battery & Min/Max Cell Voltages, Remaining & Full Capacity (mAh), plus optional Extra Battery (Slave BMS) sensors.
- **Switches (9):** AC Output, X-Boost, USB Output, DC 12V Output, Beeper, AC Always On, Solar Priority, Backup Reserve, AC Charging Pause.
- **Numbers (5):** AC Charging Power (200–1200 W), Max Charge Level (50–100%), Min Discharge Level (0–30%), Backup Reserve Level (5–100%), Screen Brightness (0–3).
- **Selects (6):** DC Charge Current (4A/6A/8A), Screen Timeout, Unit Timeout, AC Timeout, DC Timeout, AC Output Frequency (50/60 Hz).

---

## Option 1: Home Assistant Integration (HACS — Recommended)

Runs a lightweight embedded `asyncio` MQTT 5.0 TLS server directly inside Home Assistant. No external MQTT broker or Docker container needed.

### 1. Install via HACS
1. In Home Assistant, open **HACS → Custom repositories**.
2. Add `https://github.com/Rinascimento-Digitale/ecoflow-local` with category **Integration**.
3. Install **EcoFlow Local** and restart Home Assistant.
4. Go to **Settings → Devices & Services → Add Integration → EcoFlow Local** and configure:
   - **Local MQTT TLS port** (default `18883`)
   - **Allowed source IP(s) or CIDR(s)**: the source IP Home Assistant will see for incoming connections — either your EcoFlow unit's static IP (e.g. `192.168.1.50`) or your router's LAN IP (e.g. `192.168.1.1`) when using the hairpin NAT rule below. Connections from any other host are rejected.
   - **Allowed device serial number(s)**: your EcoFlow unit's serial number (e.g. `R331...`, comma-separated if you have multiple units). Telemetry for unconfigured serials is ignored.

The integration automatically generates a 10-year self-signed certificate for `*.ecoflow.com` in `.storage/ecoflow_local/certs/`.

### 2. Redirect port `8883` & block WAN on your router

Give your EcoFlow unit a static DHCP lease (e.g., `192.168.1.50`) and redirect its outbound TCP `8883` traffic to your Home Assistant host (e.g., `192.168.1.10:18883`).

#### Example: MikroTik RouterOS 7
```routeros
# Redirect EcoFlow MQTT TLS (8883) to Home Assistant (18883)
/ip firewall nat add chain=dstnat action=dst-nat src-address=192.168.1.50 protocol=tcp dst-port=8883 to-addresses=192.168.1.10 to-ports=18883 comment="ecoflow-mqtt"

# Hairpin NAT (required when EcoFlow and Home Assistant are on the same subnet)
/ip firewall nat add chain=srcnat action=masquerade src-address=192.168.1.50 dst-address=192.168.1.10 protocol=tcp comment="ecoflow-hairpin"

# Block EcoFlow internet access (place before fasttrack/established rules)
/ip firewall filter add chain=forward place-before=1 action=drop src-address=192.168.1.50 out-interface-list=WAN comment="ecoflow-block-wan"

# Drop existing cloud session so it reconnects locally immediately
/ip firewall connection remove [find src-address~"192.168.1.50"]
```

Within ~30–90 seconds (keepalive interval), the DELTA 2 connects locally and all entities are automatically created in Home Assistant.

---

## Option 2: Docker Compose MQTT Bridge

If you prefer running an isolated Mosquitto TLS broker + Python bridge pushing Home Assistant MQTT Discovery to your existing Mosquitto broker:

```bash
cp .env.example .env
# Edit .env with your Home Assistant Mosquitto host and credentials
docker compose up -d --build
```

Then point your router's `dst-nat` rule for port `8883` to port `18883` on the Docker host.

## License

MIT — [Rinascimento Digitale](https://rinascimento-digitale.org)
