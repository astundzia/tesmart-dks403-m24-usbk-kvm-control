# Wire the TESmart DKS403-M24-USBK control cable

Set the **DSD TECH SH-U09C5 to 3.3 V TTL**. The KVM has its own power supply. USB powers the converter. Only **GND, TXD and RXD** run between them. Leave the converter’s **VCC** and the plug’s **3.3 V tip** disconnected. A 5 V TTL or RS-232 adapter can damage the KVM.

![The computer connects to the male end of a USB-A data extension. The female end receives the converter. Converter GND connects to the plug sleeve, TXD to ring 2, and RXD to ring 1. The tip stays open. The plug goes to rear UART jack 9.](kvm-uart-wiring.svg)

## Gather the parts

| Quantity | Part | What to look for |
| --- | --- | --- |
| 1 | **DSD TECH SH-U09C5 USB-to-TTL converter** | Selectable 3.3 V logic and an included jumper ribbon. [Exact converter](https://www.amazon.com/dp/B07WX2DSVB) |
| 1 | **3.5 mm male TRRS plug with four screw terminals** | Choose **5 Pack/Male** on this listing. One plug is enough. Count three insulating rings separating four metal contacts. [Exact breakout](https://www.amazon.com/dp/B07V4W6RGY) |
| 1 | **USB-A male-to-female data extension cable** | A separate cable long enough to reach from the KVM to the controlling computer. For a USB-C-only computer, add a USB-C to USB-A data adapter or hub. |
| 3 | **Conductors** | Use three strands of the included jumper ribbon. Three individual 2.54 mm female-to-bare-wire leads also fit. |

For assembly, gather a small screwdriver that fits the screw heads, wire cutters and strippers, tape for labels and insulation, and a multimeter with a continuity setting.

![The two kits laid out on a table. A male screw-terminal plug is at upper left, the clear USB converter at center and the jumper ribbon below. The USB extension cable is a separate item.](kvm-kit-contents.jpg)

## Set the converter to 3.3 V

1. Disconnect the converter from USB. Switch the KVM off and unplug its 12 V supply. Keep the 3.5 mm plug out of the KVM while assembling the cable.
2. Hold the clear converter **chip-side up, USB plug pointing right**. In the rectangular opening in the clear case, look at the right-hand 4×2 voltage-selector header (ignoring the adjacent 3×2 auxiliary header to its left) and fit the voltage jumper over the pair marked **3V3**.
3. Check the six pins projecting from the **left edge**. From top to bottom they are **VCC, GND, TXD, RXD, RTS, CTS**. If a black test cap joins **TXD** to **RXD**, remove it. Leaving it there sends commands back to the converter. Keep the separate **3V3** jumper in place. [DSD TECH jumper diagram, PDF p. 5](https://pub-mediabox-storage.rxweb-prd.com/exhibitor/products/exh-e1441885-e954-4a40-9c38-547b31a7d01d/product-documents/pro-a768ec17-381a-4583-b36a-e047f8e070c6/ee8b1e3a-2232-44ac-8f48-08d632f3d0a7.pdf#page=5)

## Match the breakout screws to the plug

The free **tip** points left in this drawing, and the black plug body is on the right. Reading from left to right, the contacts are **tip, ring 1, ring 2, sleeve**. TESmart support supplied the signal assignments for this model.

![Horizontal TRRS plug with the tip at left. The tip carries 3.3 V, ring 1 carries KVM TX, ring 2 carries KVM RX, and the sleeve next to the body is ground.](trrs-contacts.svg)

Set the meter to continuity with the black probe in **COM** and the red probe in **V/Ω**. Touch the probes together to hear the beep or see a near-zero resistance. Put one probe on a metal plug contact and touch the other probe to each screw or its metal clamp. **Exactly one screw should beep for each contact.** Label it using the table. Screw order can vary between breakouts.

| Plug contact | Signal at the KVM | Label on its screw |
| --- | --- | --- |
| **Tip** | VCC 3.3 V | **EMPTY** |
| **Ring 1** | KVM_TX sends replies | **RXD** |
| **Ring 2** | KVM_RX receives commands | **TXD** |
| **Sleeve** | Ground | **GND** |

## Attach the three wires

1. Hold one end of the ribbon against the converter header and mark its orientation. If the connector has four sockets, align them with **VCC, GND, TXD, RXD**. Trace the GND, TXD and RXD conductors to the other end and label them. Ribbon colors vary. If the connector hides a wire, use continuity between its two ends to identify it.
2. Keep the converter-end sockets intact. With the ribbon disconnected, cut the sockets off the **three labeled wires at the breakout end**. Strip just enough insulation for the clamps to cover the copper. Individually insulate the end of any unused conductor, especially the one aligned with VCC.
3. Clamp **RXD to ring 1**, **TXD to ring 2**, and **GND to the sleeve** using the screw labels. Gently tug each wire. Check that the clamps hold and that no copper strands reach a neighboring terminal. Leave the tip’s screw empty.

## Test before connecting power

Leave the ribbon **off the converter** and the plug **out of the KVM**. Probe each finished connection from its ribbon socket all the way to the metal plug contact.

| Converter-end socket | Only plug contact that should beep |
| --- | --- |
| **GND** | Sleeve |
| **TXD** | Ring 2 |
| **RXD** | Ring 1 |

Hold one probe on the **tip** and touch the other to each ribbon socket. All readings should be open. Check every unused ribbon socket against **all four** plug contacts, then check the pairs of metal plug contacts against each other. These should all be open too. If you hear an unexpected beep, check for a stray strand or swapped wire before plugging anything in.

## Connect to the KVM and read its status

1. Fit the ribbon to the converter in the marked orientation. With USB and KVM power still disconnected, seat the TRRS plug in the KVM’s **rear UART / IR receiver jack, item 9**. Remove the IR extension first if it occupies this jack. The front 3.5 mm jack carries audio. [TESmart rear-panel diagram, PDF p. 14](https://support.tesmart.com/hc/en-us/article_attachments/53712293775897#page=14)
2. Switch the KVM back on using its own supply. Plug the converter into the extension cable’s **female USB-A socket**. Plug the extension’s **male USB-A plug** into a USB data port on the **computer running the controller**. This keeps the serial connection available when you switch the KVM’s shared USB devices.
3. In the project folder, run `./tesmart-kvm.py status` on macOS or Linux, or `py -3 tesmart-kvm.py status` on Windows. A `routing:` line and a `focus:` line confirm that commands and replies both pass through the cable. Reading status leaves the display assignments in place.

If the converter appears under `ports` but `status` times out, unplug USB and KVM power. Confirm the rear jack, the 3V3 selector on the right-hand 4×2 header, the removed TXD/RXD test cap, and the three continuity readings above (the KVM communicates at **9600 baud, 8N1**). On Linux, if you see `Permission denied`, add your user to `dialout` (Debian/Ubuntu/Fedora) or `uucp` (Arch) and re-login, or add a udev rule for FTDI `0403:6001`. [Controller troubleshooting](../README.md#troubleshooting)
