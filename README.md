# Corner Lab

Corner practice for Assetto Corsa. Pick a corner, drive it, and the app puts you back at the start to go again.

![Corner Lab running in Assetto Corsa](docs/screenshot.png)

https://github.com/user-attachments/assets/a050454b-150f-4d6b-bcf4-08cc5b6a4368

After each run it shows your time and one thing to work on, based on how you drove: sliding tires, locked front brakes, lifting off the gas, or too many steering corrections.

There are five corners: hairpin, medium, fast sweeper, tightening and chicane.

> Early version, tuned and tested with the MX5 Cup. Other cars should work, but you may need to adjust entry speed and gear in the app's settings. Technique advice may be less accurate in cars with very different tires.

## Install

You need Assetto Corsa with [Custom Shaders Patch](https://acstuff.ru/patch/) 0.3 or newer.

1. Download `CornerLab.zip` from [Releases](../../releases).
2. Drag it into Content Manager and install both items, the app and the track.

To install by hand, extract the zip into your main `assettocorsa` folder.

## Use

1. Start a Practice session on the **Corner Lab** track, with no opponents and dry weather. Turn off tire wear, damage and penalties.
2. Get in the car, move the mouse to the right edge of the screen and open **Corner Lab**.
3. Pick a corner.
4. Straighten the wheel and press the gas. The car waits until you do, then launches at speed.

After a mistake, lift off the gas before the next launch. To skip the wait, turn on **Launch automatically** in the app's settings. You can also set a restart button there.

Three cones mark 100 m before turn-in, two mark 50 m, and one marks turn-in. The clock runs between the two white lines.

Only clean runs can set a best time. Best times are saved for each combination of corner, car, entry speed and entry gear.

## Build from source

```
pip install numpy pillow
python build_track.py
```

This creates `dist/CornerLab.zip`. To add or change a corner, edit `CORNERS` in `build_track.py` and build again. The track and the app's timing data are generated together.

To run the tests, build first, then:

```
pip install lupa
python tests/check.py
```

## Reporting a problem

Include your car, your Custom Shaders Patch version and `Documents\Assetto Corsa\logs\log.txt`. Check the log for personal details, such as your Windows username, before posting it.

## License

[MIT](LICENSE). The respawn approach is adapted from [AC Corner Practice](https://github.com/MikoSh95/ac-corner-practice) by Piotr Mikosz, also [MIT](app/LICENSE-AC-Corner-Practice.txt).
