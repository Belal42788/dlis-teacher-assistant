# Adapting the program to another school

Everything the school can change is changed **in the code**, never from a screen. One file holds the numbers:

`app/core/school_config.py`

| What | Setting |
| --- | --- |
| School name (Arabic / English), seal text, signature titles | `SCHOOL_NAME_AR`, `SCHOOL_NAME_EN`, `SCHOOL_SHORT`, `PRINCIPAL_*`, `TEACHER_*` |
| Parts of the weekly mark sheet (name, Arabic name, mark) | `PARTS` (a teacher can still add or remove parts on his own sheet) |
| Term work out of N (the parts are converted to N), or the plain sum of the parts | `TERM_MAX` (`None` = plain sum) |
| Final exam mark | `FINAL_MAX` |
| One subject with its own marks (Art out of 60, ...) | `SUBJECT_MAX` |
| Grade labels (percentages) | `GRADE_SCALE` (the administration can still change them on the school server) |
| Certificate colours, logo and fonts | `COLORS`, `CERT_LOGO`, `CERT_FONT_*` |

Nothing has to add up to 100: the total of a subject is its term work plus its final exam, and the grade label is a percentage of that total.

After a change run `python3 -m unittest discover -s tests`. `school_config.check()` is part of the tests and says in words what is wrong.

## What is a file, not a setting

| What | File in `resources/` |
| --- | --- |
| School calendar, trimesters and their names | `school_calendar.json` |
| Bell times and breaks | `bell_schedule.json` |
| Logo, app icon | `logo.png`, `icon.*` |
| School map | `school_map.json` |
| Word templates | the `.docx` files |

## The school server

Each school has its own Supabase project: run `server_setup/schema.sql` in its SQL editor (it can be run again at any time), type its address and key in the teacher app (School server), and put the same address in `portal/config.js` for the families' site. Results are stored with the maximums they were marked out of (`results.avg_max`, `results.final_max`), so changing a number in `school_config.py` never rewrites results that were already published.

## Not done yet (decided later)

A second language besides Arabic and English, free class names with a promotion map, 2 to 4 named trimesters set from one place, and a daily attendance register.
