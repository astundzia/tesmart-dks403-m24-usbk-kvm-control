# Print and assemble the TESmart KVM control cable case

This two-piece case holds the **DSD TECH SH-U09C5** USB-to-UART converter and a **3.5 mm male TRRS screw-terminal plug**. The 3.5 mm plug goes into the TESmart DKS403-M24-USBK’s rear UART jack. A USB-A data extension connects the other end to the computer running the controller. The closed case measures **105.27 × 34.77 × 20.00 mm**, excluding the connectors. [Parts list and wiring guide](../docs/WIRING.md)

![Closed case with the TRRS plug at left and a seated USB extension at right.](assembled-usb-extension.png)

## Choose what to print

| What you need | Files |
| --- | --- |
| **Complete case** | Print one [base](base.stl) and one [lid](lid.stl), or open the [Bambu H2D case plate](h2d-case.3mf). If you already have the base with four sliding-lock tracks, print just the lid. |
| **Check the TRRS plug and front lock** | The 46 mm [test base](test-base.stl) and [test lid](test-lid.stl) include the plug pocket, terminal stops and both front detents. The [H2D fit-test plate](h2d-fit-test.3mf) contains the pair. Use the full case to test the USB end and rear lock. |
| **Check your USB extension or TRRS plug** | Print the [connector gauge](fit-gauge.stl). Pass the female extension’s plastic nose through the USB opening. Use the other opening to check that the TRRS plug can fully seat in the KVM. |

Print at **100% in millimeters**, with the **base floor down** and the **lid lettering down**. The four lid shoes point up. When importing individual STLs, place them side by side as separate objects.

The H2D plates use ABS, a 0.4 mm nozzle, textured PEI, 0.20 mm layers, two walls, 15% infill, and supports off (enabling Arachne wall generation or thin-wall detection is recommended for the 0.50 mm walls behind the tracks and lift grips). For PLA, select your PLA filament preset and reslice. Allow roughly 45 minutes and 9 g of ABS for the lid, 71 minutes and 21 g for the full case, or 48 minutes and 9 g for the short test pair on those settings. Print `fit-gauge.stl` flat on the bed; note that its TRRS opening is 0.30 mm looser in width than the final base rails (designed primarily to check the USB extension boot and rough TRRS envelope). Your slicer will give an estimate for your machine.

## Try the lid on the empty base

Find the four **shoes** on the inside of the lid and the matching entry slots along the base walls. Point the narrow TRRS ends of both halves the same way. The four chevrons on top of the lid point toward the TRRS plug.

![Open base, connector gauge and lid underside. Labels identify the side grip, front detent, rear lift cam, USB bezel, pin clearance and the pads holding each adapter.](case-preview.png)

**To close**, start with the lid offset **6 mm toward USB**. Lower all four shoes into their slots. Keeping the lid level, slide it **6 mm toward TRRS**, following the chevrons. Press down until the lid sits flush on both sides.

**To open**, disconnect both ends of the cable. Pinch the lid at the two side grip recesses and **lift it about 1.15 mm** to clear the stops. Keep it at that height, **slide 6 mm toward USB**, then lift it off.

![Side view of a single track. To close, lower the lid shoes into the USB-side slots, slide 6 mm toward TRRS and press flush. To open, lift the lid 1.15 mm, slide 6 mm toward USB and lift free.](lid-lock.svg)

Check each end of the closed lid with a gentle lift. The front detents and rear cams should resist before either end rocks visibly. The short sample lets you test the front detents by inverting it over your hand. Actual play and release force depend on your print.

## Wire and install the adapters

1. Disconnect USB and unplug the KVM's power supply. Remove the protective cap from the converter's USB plug. Keep the converter in its clear housing, set its voltage jumper to **3V3** on the **right-hand 4×2 voltage-selector header** (ignoring the adjacent 3×2 auxiliary header), and remove any test cap bridging **TXD** and **RXD**.
2. Identify the breakout screws with a continuity meter. Connect converter **RXD to ring 1**, **TXD to ring 2**, and **GND to the sleeve**. Leave the plug tip and the converter’s VCC, RTS and CTS pins unconnected. Check each finished lead from socket to plug contact. [Illustrated wiring and meter checks](../docs/WIRING.md)
3. Put both housings on the tray floor with the green terminal block and the converter header facing each other. The tapered black nose projects through the narrow end. The USB plug sits between the corner stops at the opposite end.
4. Route the three wires between the rear corners of the green block. Allow a gentle bend at each end and keep all three wires below the rim. Close the lid with the extension unplugged. Check that both sides sit flush and the lid opens without catching the jumper or pins.

![Top view with the clear converter facing the green screw block. Three wires connect the two adapters. Wire colors and screw order are illustrative.](assembled-wiring-top.png)

The lid frames the **top and sides** of the USB plug. The entrance flares from **18.50 mm wide × 11.15 mm high** at its narrowest point to **19.30 mm wide × 11.55 mm high** at the outer face. The extension shown is an example with a molded female USB-A plug. Compare your cable with the lid on and off. It should seat to the same depth, with the lid flush and the converter resting on the tray floor.

![Empty USB end showing the lid bezel, its flared entrance and the base floor.](usb-bezel.png)

With USB and KVM power disconnected, fully seat the TRRS plug in the **rear UART / IR receiver jack**. Support the extension cable so its weight stays off the jack. Reconnect KVM power and plug the extension into the controlling computer. From the project folder, read the KVM with `./tesmart-kvm.py status` on macOS or Linux, or `py -3 tesmart-kvm.py status` on Windows. Look for both `routing:` and `focus:`. [Controller guide](../README.md) · [Bitfocus Companion setup](../companion/README.md)

## Fit dimensions and Fusion source

The final case was printed and confirmed to work with the adapters used for this build. The table gives the hardware measurements and the clearances specified in CAD. Release force and residual lid play on the finished print are unmeasured.

| Feature | Dimensions and fit |
| --- | --- |
| TRRS housing | Designed around a 23.37 mm wide × 12.60 mm high body, with 0.25 mm clearance per side. The two rear stops sit 19.35 mm from the front face and leave an 18 mm opening for wires. Target end play is 0.30 mm. |
| TRRS hold-down | The liner projects 1.80 mm below the lid over the black molding, leaving 0.20 mm of clearance. It steps back to a 1.00 mm projection over the green terminal block, leaving 0.40 mm above its measured envelope. |
| USB housing and pads | The clear shell measures 55.17 × 25.07 × 11.70 mm. Its guides allow 0.40 mm per side and 0.80 mm total end play. Two pads near the metal USB plug project 2.30 mm from the lid to meet the shell’s solid edges. |
| Jumper and pins | The tallest measured pin stood 1.10 mm above the base rim. The pocket ceiling sits 2.20 mm above that rim, or 16.20 mm above the tray floor, through the full slide. Nominal pin clearance is 1.10 mm. |
| Lid and lettering | The lid is 4.20 mm thick around the pocket, with 1.60 mm of material where lettering crosses the pocket. The letters are 8.8 and 6.6 mm tall, recessed 0.40 mm. Each chevron has a 0.30 mm chamfer at 45°. |
| Sliding locks | Each rigid shoe is 5.14 mm long with 0.25 mm end clearance, a 2.05 mm shank, a 1.15 mm root radius and 1.00 mm lateral engagement. A 0.95 mm step holds it in the seated pocket. |
| Vertical retention | In CAD, the detents and cams meet their keepers between 0.03 and 0.04 mm of level lift. Lifting either end alone engages its keeper by 0.05 mm. Peak local squeeze per side is 0.14 mm at the TRRS end and 0.12 mm at the USB end. |

![The original TRRS breakout and clear USB converter with their wire entries facing one another.](hardware-layout.jpg)

For another TRRS breakout, note that the shipped `base.stl` and `test-base.stl` already include the `5.15 mm` stop offset (`TRRS_STOP = 19.35 mm`, from `OLD_TRRS_STOP = 24.5 mm`, `MEASURED_GAP = 5.45 mm`, and `TRRS_AXIAL_PLAY = 0.30 mm`), and `lid.stl` / `test-lid.stl` include the `1.80 mm` hold-down liner. If your breakout sits loose in the shipped `test-base.stl` with a remaining gap `g`, set `MEASURED_GAP = 5.15 + g` (or set `TRRS_STOP` directly); if your breakout is longer than `19.05 mm`, regenerate a test base with `MEASURED_GAP = 0.30` first to measure against the original `24.5 mm` stop. For `MEASURED_LID_GAP`, measure down from the open base rim (14.00 mm above the tray floor, coplanar with the flat lid underside) to the top of the black molding (reference measurement: `2.00 mm`). [Reference caliper photo from prototype base](measure-trrs-gap.png)

Open the [editable Fusion design](tesmart-adapter-case.f3d) to inspect the named features. To regenerate dimensions, edit the [BuildCase script](fusion/BuildCase/BuildCase.py), set `OUTPUT` to your export folder, then add the `fusion/BuildCase` folder in Fusion’s **Scripts and Add-Ins** and run **BuildCase**. The script exports the full case, short test pair, connector gauge and Fusion archive. Reimport the new STLs into your slicer.

The sliding guide and short fit sample were inspired by [ERALabs’ sliding box](https://makerworld.com/en/models/1669730) and [Johnny Spaceboots’ parametric enclosure](https://makerworld.com/en/models/3060310).
