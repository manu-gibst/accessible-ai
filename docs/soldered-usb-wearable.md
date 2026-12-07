# Soldered USB-powered wearable, current attached camera

## What this build contains

The Seeed XIAO ESP32-S3 Sense and its existing camera stay together. A power bank supplies the XIAO through USB-C. The external push button and three-pin vibration **module** are wired directly to the XIAO's existing header pins with short insulated wires. The LED, LiPo, battery pads, and slide switch are unused.

This replaces the breadboard wiring only. Firmware, phone hotspot, public server address, and web app stay as already tested. The antenna remains clipped into the U.FL socket; secure its paper backing later without pulling the coax.

The user verified the current breadboard setup on the power bank: a button press produced the acceptance buzz and the photo appeared in the app. The external LED is excluded from this build. Keep the breadboard as a working reference until the soldered wiring is ready.

After soldering, the user verified the button, camera upload, real AI answer, and one acceptance buzz followed by two ready buzzes. A later power cycle briefly left Wi-Fi disconnected; turning the phone hotspot back on in 2.4 GHz mode restored `wifi=connected` and `ws=connected`. The real provider was then started with `scripts/host_contabo.py --no-desktop` and a live request reached `ready`. The PC and connector must remain running for the hosted route to work.

In the review flow, pressing the hardware button stages the photo without starting AI and gives one short capture buzz. Press it again to replace that pending photo, including while AI is answering the previous photo. The prior answer still gives its two ready buzzes. Open the app's **Camera photo** section, inspect the preview, and press **Submit photo** after the current answer is ready to generate the next answer; that gives another short buzz. **Discard photo** clears a bad capture and gives one long buzz.

## Complete schematic for the current USB build

![Physical wiring layout with colored wires](usb-wearable-layout.png)

The image shows the board's labelled back side. The green and blue wires cross in the drawing but are **separate insulated wires**, not a connection. The black branch is the only shared junction.

```text
                  POWER BANK (USB output)
                           │ USB-A to USB-C cable
                           ▼
                 XIAO ESP32-S3 Sense
                 ┌──────────────────┐
  camera module ──┤ camera connector │  (existing connection; do not solder)
  2.4 GHz antenna ┤ U.FL socket       │  (existing snap-on connector)
                 │                  │
                 │ D1  ─────────────┼──────── button contact A
                 │ GND ──┬──────────┼──────── button contact B
                 │       └──────────┼──────── motor module GND
                 │ D0  ─────────────┼──────── motor module IN
                 │ 3V3 ─────────────┼──────── motor module VCC
                 └──────────────────┘

Button: normally open. Contact A and B connect only while pressed.
Motor: use the existing three-pin driver module, not a bare motor.
```

**XIAO pin positions:** Hold the board with its **back and printed pin labels facing you**, USB-C at the top. Read the actual printed labels before soldering:

```text
                USB-C
                  ▲
  left edge                    right edge
  5V     [unused]              D0  → motor IN
  GND    → shared ground        D1  → button contact A
  3V3    → motor VCC            D2  [unused]
  D10    [unused]               D3  [unused; LED omitted]
  D9     [unused]               D4  [unused]
  D8     [unused]               D5  [unused]
  D7     [unused]               D6  [unused]
```

| Connection | Wire suggestion | Solder at the component end |
|---|---|---|
| XIAO `D1` → button | Green | One leg of the working contact pair |
| XIAO `GND` → button and motor | Black | Branch to the button's opposite contact and module `GND` |
| XIAO `D0` → motor `IN` | Blue | Module pin marked `IN` |
| XIAO `3V3` → motor `VCC` | Red | Module pin marked `VCC` |
| Power bank → XIAO USB-C | USB cable | Plug in after inspecting the solder joints |

The four-leg tactile button has two legs on each electrically joined side. Use one leg from each side; diagonally opposite legs are a reliable choice. The vibration module already has its driver circuit; do not substitute a bare two-wire motor on D0. Leave `D3` unconnected; the existing firmware may still command it, which is harmless when no LED is attached.

With the board's **back facing you and USB-C at the top**, the printed labels show `GND` and `3V3` on one edge and `D0`, `D1`, `D2`, `D3` on the other. Follow the labels rather than counting pins from memory. Do not connect anything to `5V`, `BAT`, `D2`, or the camera connector.

## Assembly order

1. **Preserve the working reference.** Take one clear overhead photo of the complete breadboard circuit. Label four wires `D0`, `D1`, `3V3`, and `GND`. Unplug USB and keep the LiPo separate. Only then remove the XIAO and components from the breadboard.
2. **Choose flexible wire lengths.** Allow enough slack for the button and motor to reach their fabric positions without pulling a XIAO pin. Cut and strip only a few millimetres at each end. Slip heat-shrink tubing onto the wire *before* soldering each joint.
3. **Prepare the button.** Solder one wire to a leg on one side and a second wire to a diagonally opposite leg. Insulate both joints separately. These wires will become `D1` and `GND`.
4. **Prepare the motor module.** Attach one wire to each printed `IN`, `VCC`, and `GND` pin. Keep the three insulated terminals apart. Label them before going further.
5. **Connect the XIAO's signal pins.** Solder the button wire to `D1`, motor `IN` to `D0`, and motor `VCC` to `3V3`. Use the exposed header pin tails, keeping each joint clear of its neighbor. Let each joint cool before insulating it.
6. **Make one ground junction.** Join the button and motor ground wires to one short insulated wire. Cover that junction completely with heat shrink. Solder the single other end to the XIAO pin labelled `GND` and insulate it. This gives both parts the same ground without crowding the XIAO pin.
7. **Inspect before power.** Look for solder bridges between adjacent XIAO pins, loose wire strands, exposed joins, or a wire touching the camera ribbon or antenna socket. The `3V3` and `GND` connections must remain separate. If unsure, send a close photo before plugging in USB.
8. **Bench test on PC USB first.** Connect the XIAO to the PC, confirm `camera=ready`, `wifi=connected`, `ws=connected`, and test the button and motor with the existing diagnostics. Once both work, move USB power to the power bank and repeat one capture through the web app.
9. **Add strain relief, then sew.** Anchor the insulated wire bundle and USB cable to a small nonconductive backing with tape or thread. A pull on the cable should reach the backing rather than a XIAO solder joint. Sew a removable fabric holder around that backing, with lens, button, antenna, and USB connector accessible. Do not sew through the electronics.

## Stop points

- Keep USB disconnected whenever moving or soldering wires.
- Do not solder to or heat the LiPo cell. It is not part of this USB build.
- If the board becomes unusually hot, a wire smokes, or the power bank turns off on connection, unplug immediately and recheck the `3V3`/`GND` joints before retrying.
- The exposed header joints and jumper-sized wires need strain relief before the assembly is worn; solder alone is not a mechanical mount.
