# ABB B21, B23 and B24 for Home Assistant

**English** | [Deutsch](https://github.com/anwa/ha-abb-b2x/blob/main/README.de.md)

Reads ABB energy meters of the B series (B21, B23 and B24) through a Modbus
TCP gateway. Everything is set up in the UI, no YAML needed. The integration
uses Home Assistant's shared Modbus connections: all devices behind one gateway
share a single connection, also those of other integrations that use it.

This is an unofficial project, not affiliated with ABB.

> **Status:** Version 0.1.0 runs with eight real meters of the types B23 112-100
> and B23 212-100 (firmware B1.23.0 to B1.30.0). The B21 and B24 have been
> tested against a simulated meter only.

## Requirements

- Home Assistant 2026.12 or newer
- Meters with RS485 set to the Modbus protocol (not EQ-Bus), each with its own
  Modbus address
- A gateway from RS485 to Modbus TCP (e.g. Waveshare). Baud rate and parity
  are set on the gateway and must match the meter. Serial adapters connected
  directly and "RTU over TCP" are not supported.

## Installation

**Marketplace:** Open *Settings → Marketplace*, select *Add from link* and
enter `https://github.com/anwa/ha-abb-b2x`. Then open the repository in the
list and install it.

**Manually:** Copy the folder `custom_components/abb_b2x` to
`<config>/custom_components/` and restart Home Assistant.

## Setup

*Settings → Devices & services → Add integration → ABB B21/B23/B24*

Add one entry per meter: a name, the host and port of the gateway, and the
Modbus address. From the second meter on, the gateway and the next address
are already filled in. A meter is identified by its serial number.

- **Reconfigure** changes the host, port or Modbus address.
- **Configure** changes the reading interval (5 s, from 2 to 300 s).

**Moving from YAML:** A Modbus hub in the YAML configuration keeps a
connection of its own and does not share it. It is best to move all devices
behind a gateway at once and then remove the hub from the YAML file.

## Sensors

| Sensor | Enabled by default | Read |
|---|---|---|
| Voltage and current per phase | yes | every interval |
| Power, total and per phase | yes | every interval |
| Frequency, power factor | yes | every interval |
| Voltage between phases, neutral current | no | every interval |
| Reactive and apparent power, total and per phase | no | every interval |
| Power factor per phase, phase angle, quadrant | no | every interval |
| Energy import, energy export | yes | every 60 s |
| Energy net (import minus export) | no | every 60 s |
| Reactive and apparent energy: import, export, net | no | every 60 s |
| Energy import per phase | no | every 60 s |

What a meter measures depends on its variant. Values it reports as "not
available" during setup do not become sensors. For the energy dashboard, use
"Energy import" and "Energy export". Tariff counters, resettable counters, and
inputs and outputs are not read.

## When something goes wrong

- A lost answer is asked for again right away.
- If polls fail, the last values are kept for up to two polls. From the third
  one on, the sensors are unavailable.
- If a meter with a different serial number answers at the address, the entry
  does not start. This keeps the histories of two meters apart after a meter
  was replaced.
- If an answer is lost while an entry starts, Home Assistant tries again, so no
  sensors go missing.
- The integration only reads. It never writes to the meter.

## Development

The registers come from chapter 9 of the [B23/B24 user manual](https://library.e.abb.com/public/6d7783fdb45ace75c1257c3f00474022/B23_B24_User_Manual.pdf.pdf).
The tests run a real Home Assistant core against a fake Modbus
gateway and need Python 3.14:

```
pip install -r requirements-test.txt
pytest
```

## License

[MIT](LICENSE)
