"""Write lab_log.txt: one year of an optics lab's logbook, about 50k tokens. Usage: gen.py <folder>"""

import random
import sys
from datetime import date, timedelta
from pathlib import Path

TRUE = {
    "01-19": "Beam had drifted off iris 2 over the weekend; steered it back with M3 and M4.",
    "02-24": "Redid the full alignment from the laser head to the sample plane after the shutter swap.",
    "03-30": "Walked the beam back onto both irises. Pointing is fine again.",
    "05-07": "Someone bumped the table. Beam path realigned, about 40 min.",
    "06-15": "Recentred the beam on both pinholes with the two steering mirrors.",
    "07-21": "Beam was clipping on the objective; corrected the pointing with the last two mirrors.",
    "09-02": "Adjusted M1 and M2 until the beam went cleanly through both apertures again.",
    "10-13": "Morning power was 30% low because of mispointing. Brought the beam back onto the reference marks.",
    "11-26": "Touched up the beam alignment on the breadboard before the long run.",
}
DECOY = {
    "01-12": "Checked the beam alignment against the irises: still good, nothing touched.",
    "02-10": "Beam looks slightly off on iris 2. Will realign on Monday if it gets worse.",
    "03-05": "Realigned the sample stage to the goniometer axis. Beam not touched.",
    "04-14": "Min asked whether the beam needs realigning. Looked at it, no.",
    "05-28": "Realigned the camera to the detection arm; laser side untouched.",
    "06-30": "The alignment laser for the interferometer arrived, still in its box.",
    "08-11": "Planned to walk the beam today, but the chiller alarm took the whole afternoon. Not done.",
    "09-17": "Wrote up how we realigned the beam on 2 September for the wiki.",
    "10-27": "Aligned the polarizer axis with the lab vertical (Malus scan).",
    "12-08": "Beam position on the irises compared with the November marks: no change.",
}
FILL = [
    "Took {n} speckle frames of sample {s}, exposure {e} ms. Contrast {c}.",
    "Chiller at {t} C, flow normal. Laser warm-up {m} min before the first frame.",
    "Sample {s} dried out at the edge; discarded frames after number {n}.",
    "Swapped the ND filter to OD {o} because the camera saturated on sample {s}.",
    "Power at the sample plane {p} mW, same meter as last week.",
    "Backed up {n} files to the group drive. Checksums match.",
    "Prepared {m} ml of the colloid suspension, volume fraction {c}.",
    "Mirror mount M{k} is squeaky, ordered a replacement knob. Did not move it.",
    "Camera dark frames retaken: mean {t} counts, standard deviation {c}.",
    "Group meeting ran long, only one scan today: sample {s}, {n} points.",
    "Cleaned the cuvettes with ethanol, {m} pieces. Two are scratched.",
    "Fit of the {s} data: slope {c}, residuals look random.",
    "Room at {t} C, humidity {n}%. The dehumidifier needs a new filter.",
    "Vibration check of the table: peak at {m} Hz from the pump next door.",
    "Goniometer scan of {s} from 0 to {m} degrees, step 0.5.",
    "Collected the irises borrowed by the other lab and put the spare lens back in its box.",
    "Wavelength checked with the spectrometer: 632.8 nm, nothing unusual.",
]
rng = random.Random(7)
day, out = date(2026, 1, 5), []
while day <= date(2026, 12, 18):
    key = f"{day:%m-%d}"
    notes = [
        rng.choice(FILL).format(
            n=rng.randrange(20, 900),
            s=f"{rng.choice('ABCDEF')}{rng.randrange(1, 40)}",
            e=rng.randrange(5, 80),
            c=round(rng.uniform(0.05, 0.9), 3),
            t=round(rng.uniform(18, 24), 1),
            m=rng.randrange(5, 60),
            o=round(rng.uniform(0.3, 3), 1),
            p=round(rng.uniform(1, 9), 2),
            k=rng.randrange(1, 6),
        )
        for _ in range(rng.randrange(4, 9))
    ]
    special = TRUE.get(key) or DECOY.get(key)
    if special:
        notes.insert(rng.randrange(len(notes) + 1), special)
    if day.weekday() < 5 or special:
        out += [
            f"2026-{key} {8 + i}:{rng.randrange(60):02} [{rng.choice(['JK', 'MS', 'HL'])}] {x}"
            for i, x in enumerate(notes)
        ]
    day += timedelta(days=1)
(Path(sys.argv[1]) / "lab_log.txt").write_text("\n".join(out) + "\n")
