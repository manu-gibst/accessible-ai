# Temporary USB-powered enclosure for the current camera

## Scope

This is a removable cardboard cover for the **existing full-size breadboard** with the Seeed XIAO ESP32-S3 Sense camera attached, the D1 button, D3 LED, D0 vibration module, antenna, and jumper wires. A USB power bank supplies power through the XIAO's USB-C port. The LiPo and slide switch stay disconnected. The camera and XIAO must move together until a compatible camera extension is tested.

The full-size breadboard is too large for a comfortable head mount. Use this cover on the desk or on the *outside* of an upper-chest garment for a short trial. The eventual pocket-core/head-camera design is separate.

## Materials

- Stiff, clean cardboard; two layers for the back plate.
- Ordinary nonmetallic tape, scissors, and a pen.
- The existing USB cable and power bank.
- Optional: a small piece of soft fabric for the motor contact point and a clothing clip or chest pocket for mounting.

## Trace-to-fit plan

1. Unplug USB. Leave the XIAO and all working wires in the breadboard. Keep the LiPo disconnected.
2. Set the breadboard on cardboard and trace its outline. Cut two identical back plates with about **10 mm extra border** on all sides; tape them together. The board should lie flat on this plate.
3. Make four short cardboard edge tabs around **bare plastic edges of the breadboard**. Fold and tape the tabs over the breadboard rim so it cannot slide out. Do not tape over holes, jumper plugs, the camera ribbon, or the antenna cable. The board should still be removable by peeling the edge tape.
4. Fold a front guard from a separate strip of cardboard. Leave an open window around the **camera lens**, another around the **push button**, and a small opening for the **LED**. The guard should sit above the tallest jumper plug without touching it. Leave the sides partly open for airflow and access to the wiring.
5. Keep the vibration module on the side that will face outward or against a thin cloth contact patch, depending on where its vibration is easiest to feel. Do not put rigid cardboard between the motor and the point where you want to feel it.
6. Put the paper-backed antenna on the outside face of the cardboard, away from the XIAO and power bank. Tape **only the paper backing** at its edges. Do not bend the thin coax sharply or pull its U.FL connector.
7. Leave a large opening at USB-C. After plugging in the USB cable, make a gentle loop in the cable and tape the loop to the cardboard back plate. This takes a pull on the cable at the cardboard rather than at the XIAO socket. Route the cable down the outside of clothing to the power bank in a pocket; do not loop it around the neck.
8. Cover any exposed solder or wire ends that could touch a neighboring contact, while keeping tape off the camera lens and the board's hot components. Do not seal the XIAO tightly against skin.

### Layout, viewed from the front

```text
   outward-facing paper antenna      USB-C opening + cable loop
                 |                              |
   +--------------------------------------------------------+
   |  open lens window                                       |
   |  [ XIAO + attached camera ]    side vents               |
   |                                                        |
   |  LED opening                                            |
   |                                                        |
   |  [ external button opening ]      [ vibration module ] |
   +--------------------------------------------------------+
        cardboard guard over the breadboard's plastic rim
        double-layer cardboard back plate behind breadboard
```

## Trial before wearing

1. Place the covered assembly on a desk. Connect the USB power bank and turn on the phone's 2.4 GHz hotspot. Keep the PC app and its Contabo connector running.
2. Open the existing token-protected app page before pressing the button. Take one photo. Check that the lens is unobstructed, the photo is level, the LED lights, and the motor gives one buzz on acceptance and two when ready.
3. Gently move the USB cable and cardboard edges while observing the board. If power or Wi-Fi drops, change the cable loop or edge tabs before carrying it.
4. Keep the assembly powered on the desk for ten minutes. Check whether the cardboard or the side facing your skin becomes uncomfortably warm. Open the guard more if needed.
5. Only then try a short outside-of-clothing placement near the upper chest. Keep the lens, button, antenna, and USB cable accessible. Remove the assembly before washing clothing.

## Sew a removable holder onto a jacket or shirt

Use an old woven shirt or other nonstretch fabric for the holder. Keep the XIAO on its cardboard-backed breadboard. The holder is a **U-shaped fabric cradle** sewn to the *outside* of the garment; the center remains open so the lens, button, LED, and jumper wires stay visible. The breadboard slides in from the top and comes out for washing or repairs.

1. Put on the garment and choose a flat upper-chest area that points the camera forward. Mark the spot lightly, then take the garment off. Keep the USB route down the same side as the power-bank pocket, away from the neck.
2. Lay the cardboard-backed breadboard on the garment at the mark. Trace its outside edge. Check that you can press the button and that the antenna can sit outward rather than under the garment. Remove the electronics before cutting or sewing.
3. Cut one fabric piece about **20 mm wider and 25 mm longer** than the cardboard back plate. From its upper center, cut a large opening about **16 mm narrower than the back plate**. This leaves two roughly **18 mm side strips** joined by a **20 mm bottom strip**. The top stays open. The strips should overlap the cardboard by about 8 mm on each side. Fold raw edges under if the fabric frays.
4. Center this U over the traced outline. Sew the **outer edge of each side strip** and the **bottom edge** to the garment. Leave the inner edges of the side strips unstitched: they are lips that hold the cardboard plate. Sew through fabric only, never through the breadboard, cable, antenna, or camera board.
5. Slide the cardboard-backed breadboard down behind the side lips until it rests on the bottom strip. The lens and button must remain clear. If the fit is loose, add a short removable tape tab across one cardboard corner for this supervised prototype; do not tape a jumper plug or the camera ribbon.
6. Plug in USB-C, loop the cable gently, and tape the loop to the **cardboard**, not the XIAO. Run the cable down the garment to the power bank in a separate pocket. The antenna's paper backing should face outward and stay clear of the body.
7. Repeat the desk trial above, then a short standing and walking trial. Stop if the breadboard slides, a jumper loosens, the lens tilts, or the side touching the garment becomes uncomfortably warm.

```text
Front of garment, open at top for USB

   left fabric lip    open center     right fabric lip
          |          lens/button            |
          |        and LED visible          |
          +-------- bottom cradle ----------+

Cardboard back plate + breadboard slide behind the lips.
```

## Current limitations

- The breadboard's push-in wires can loosen during movement; this is a stationary or brief supervised carry prototype, not a durable wearable.
- The camera cannot be near the head while the XIAO stays in a pocket with the current attached camera. That requires the camera extension to be tested first.
- The USB power bank may shut itself off if it interprets the device's draw as too low. If the board stops, check the power bank before changing firmware.
- No LiPo or battery switch is part of this cover.
