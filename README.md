# DLIS Teacher Assistant

**One calm place for a school week: for the teacher, and for the families.** Built for Dar Luqman Al-Hakim International School (DLIS). Teachers get a desktop app. Parents and students get a family portal that works in any browser and as an Android app. Arabic (right to left) and English everywhere.

![Today](docs/images/en/01-today.png)

## The project in one minute

The project has three parts.

**Desktop app (Windows and Mac), for teachers.** Timetable, school calendar, the school's official Word files in one click, files, question bank, marks, and AI tools that never see a student's name. Data stays in a folder on the teacher's computer.

**Family portal (website), for parents and students.** A read-only window into what the teacher chooses to publish: grades, the week plan with homework, files by week, the class timetable, the school calendar, announcements, and messages with teachers.

**Android app, for parents and students.** The same family portal packed as an app with an icon and full screen. It is the portal itself, not a second copy.

How they fit together: the teacher works in the desktop app. When the teacher publishes something, it goes to the school's own free Supabase project. The portal and the Android app read from there. Parents never see the lesson plan, and nothing about students is in this public code.

## Family portal (parents and students)

Open it at **https://belal42788.github.io/dlis-teacher-assistant/**. A parent signs up once with a code from the school and sees their children. A student has their own account and sees the same school information. Parents and students each write as themselves.

### Home
The child's name, the current trimester and week, this week's homework, new messages, latest files and announcements, and what is coming up at school.

![Portal home](docs/images/portal-en/home.png)

### Study
The week plan (homework, material links, quiz alerts) and every file the teacher published, sorted by grade and week. New files are marked.

![Week plan](docs/images/portal-en/week.png)

### Grades
Weekly marks per subject.

![Grades](docs/images/portal-en/grades.png)

### Class timetable
Today's periods with the teacher of each, and the whole week.

![Timetable](docs/images/portal-en/timetable.png)

### School calendar
The official school calendar with holidays and exams for the child's grade.

![Calendar](docs/images/portal-en/calendar.png)

### Messages
Talk to a teacher and report a message to the school administration.

![Messages](docs/images/portal-en/chat.png)

### Students
A student account sees the same school information. A parent's conversation with a teacher shows to the student read-only.

![Student](docs/images/portal-en/student.png)

### Arabic and English
Both languages, with a text size setting. The button at the top switches between them. This is the Arabic home page.

![Arabic home page](docs/images/portal/home.png)

## Android app

The family portal packed with Capacitor, so families get an app icon and a full-screen app instead of a web page. It is built from the `portal/` folder by the **Build Android app** workflow (GitHub, Actions) and installed from the APK. Every build is signed with the school's own key, so phones update in place. Details: [`android_app/README.md`](android_app/README.md).

*The phone pictures show the portal at phone width with invented data. The Android wrapper only adds the app icon and loading screen.*

### Home
![Home](docs/images/portal-en/phone-home.png)

### Files
![Files](docs/images/portal-en/phone-files.png)

### Timetable
![Timetable](docs/images/portal-en/phone-timetable.png)

### Messages
![Messages](docs/images/portal-en/phone-chat.png)

## Desktop app for teachers

Windows and Mac. Everything is stored in a folder you choose, on your own computer.

### Your day
| | |
|---|---|
| **Today**: a timeline of your lessons and duties. The current lesson is big, the next ones are slim. It shows how far each class has got, last time's note, and starts a gentle alarm 10 minutes before a lesson (not when lessons are back to back). Cover a colleague, swap two lessons or cancel a duty for just one day. | ![Today](docs/images/en/01-today.png) |
| **Timetable**: your weekly timetable in one screen with no scrolling. Lesson times, breaks, prayer and the end of the school day are the school's structure, and the school day can be edited. | ![Timetable](docs/images/en/02-timetable.png) |
| **Calendar**: the official school calendar as a year picture (weeks line and month view). The current trimester and week are always marked. | ![Calendar](docs/images/en/03-calendar.png) |
| **Tasks and reminders**: your own tasks with importance and a deadline, plus the lesson plans that are still missing, collected automatically. Reminders with snooze and skip, and they keep working after the window is closed. | ![Tasks](docs/images/en/04-tasks.png) |

### Prepare
| | |
|---|---|
| **Create**: one page for everything you make. The official DLIS files (weekly lesson plan, short quiz, revision sheet, grading sheet, certificates and thank-you cards, lesson slides) are big tiles, next to 27 ready AI tools. You choose the class, term and week inside. | ![Create](docs/images/en/05-create.png) |
| **AI tools**: fill a short form (topic, level, how many) and get a draft you can edit: unit plans, rubrics, differentiated tasks, parent messages and more. The AI only reads **your** sources, and it never receives student names. | ![A tool](docs/images/en/06-tool.png) |
| **My files**: every file, link and message you made, kept by grade and week. One switch decides what students and parents can see. Every file you add is also available to the AI as a source. | ![Files](docs/images/en/07-files.png) |
| **Question bank and exam builder**: topic cards show how many questions you have, how they split by level, and how many were already used. Add questions by pasting, writing, or asking the AI. Tick questions from any topic or any old quiz, arrange them, and make one exam file. | ![Bank](docs/images/en/08-bank.png) |

### Your classes
| | |
|---|---|
| **Classes and students**: your classes and their lists. Paste a list once. A lesson log, curriculum progress and class insights sit beside it. | ![Classes](docs/images/en/09-classes.png) |
| **Weekly marks**: mark the week, fill full marks with one button (absent students stay empty) and upload to the LMS file. | ![Grades](docs/images/en/10-grades.png) |
| **Behaviour notes**: note a good moment or a concern in seconds, and get a ready message for the parent. | ![Behaviour](docs/images/en/11-behavior.png) |
| **Seating chart**: drag students to seats, shuffle, or order by name, then print. | ![Seating](docs/images/en/12-seating.png) |
| **School map**: the building with its floors and rooms. Click a room to see what it is. | ![Map](docs/images/en/13-map.png) |
| **Settings**: language, text size, the lesson reminders, the AI connection and the school server. | ![Settings](docs/images/en/14-settings.png) |

## Good to know
* **Student names never go to the AI.** Names are removed from every request before it leaves your computer, and put back only on your screen.
* **The AI stays inside your sources.** It answers from the books and files you gave it, not from guesses.
* **The program checks before it goes on.** When you press a button, it first checks the fields around it and tells you clearly what is missing or wrong.
* **Pluggable AI.** Many free services are listed, and you can add another one. The app explains how to get a key.
* **Parents' portal** (optional, needs the school's own free Supabase project): parents and students see only what you approve: grades, the week plan with homework and links, files, the class timetable, announcements and messages. Never the lesson plan. See *Family portal* above.
* **Updates from inside the app.** When a newer version is published, the app offers to download and install it, after checking the file.
* **Your data is yours.** It lives in a folder you pick. Each school has its own settings and its own private student lists; none of that is in this public code.

## Install
Download the installer from the **Releases** page: `DLIS_Teacher_Assistant_Setup.exe` for Windows, the `.dmg` for Mac. The app is not signed with a paid certificate, so Windows may warn: press *More info* then *Run anyway* (on Mac: right-click the app then *Open*, the first time). A guide is inside the app (*Help*).

## For developers
```
pip install -r requirements.txt
python run.py
python -m unittest discover -s tests
python scripts/e2e.py          # runs the whole app in a real browser
```
* The structure and how everything fits together: [`docs/DEVELOPER.md`](docs/DEVELOPER.md)
* The roadmap and what is done: [`docs/ROADMAP_AR.md`](docs/ROADMAP_AR.md)
* Building the installers and setting up a school (Arabic): [`docs/BUILD_AR.md`](docs/BUILD_AR.md)
* The desktop pictures are made with invented data by `python scripts/make_readme_shots.py`. The portal pictures are taken against a fake server with invented data, the same way `scripts/portal_check.py` runs the portal (`docs/images/portal` is Arabic, `docs/images/portal-en` is the same pages in English).

The Arabic version of this page: [`README_AR.md`](README_AR.md)
