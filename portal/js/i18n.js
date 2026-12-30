"use strict";
import { state } from "./core.js";

const ar = {
  app: "بوابة الأسرة", school: "دار لقمان الدولية",
  // sign in
  login: "تسجيل الدخول", signup: "إنشاء حساب", email: "البريد الإلكتروني", pass: "كلمة السر", code: "كود التفعيل من المدرسة", codeHint: "اكتب الكود اللي المدرسة سلّمته لك، وعلّم فوق إنه كود ولي الأمر ولا كود الطالب.", codeFor: "الكود ده بتاع مين", asParent: "ولي أمر", asStudent: "طالب",
  enterHint: "Enter يبعت · Shift+Enter سطر جديد",
  homeLatestPlan: "آخر خطة نشرها المعلمون",
  showPw: "إظهار كلمة السر", hidePw: "إخفاء كلمة السر", needEmail: "اكتب بريدك الإلكتروني أولاً ثم اضغط «نسيت كلمة السر».", wait: "لحظة…",
  haveAcc: "عندي حساب", noAcc: "أول مرة؟ أنشئ حساب", forgot: "نسيت كلمة السر", sent: "لو الحساب موجود هيوصلك رابط على البريد.", pw8: "كلمة السر لازم تكون 8 حروف على الأقل.",
  welcomeTitle: "أهلًا بك في بوابة الأسرة", welcomeText: "درجات وملفات وخطة الأسبوع والرسائل مع المدرسين، في مكان واحد.",
  disabled: "الحساب ده اتوقف من المدرسة. كلّم الإدارة.", unconfirmed: "البريد ده لسه متأكدش. اطلب من المدرسة تأكيده.", rate: "السيرفر بعت رسائل كتير. استنى ساعة وجرّب تاني.", badLogin: "البريد أو كلمة السر مش صح.",
  expiredCode: "الكود ده انتهت صلاحيته (الكود شغال شهر من يوم طباعته). اطلب كود جديد من المدرسة.", locked: "جرّبت كذا كود غلط، فالحساب اتقفل لحمايتك. كلّم المدرسة عشان تفتحه لك.", badCode: "الكود مش صح، أو اتستخدم قبل كده، أو مش من النوع اللي اخترته (ولي أمر أو طالب). اطلب كود جديد من المدرسة لو لزم.", net: "مش قادر أوصل للسيرفر. اتأكد من النت.", notSet: "البوابة لسه ما اتظبطتش (عنوان السيرفر ناقص).",
  newPassTitle: "اكتب كلمة سر جديدة", newPassLead: "اختار كلمة سر جديدة لحسابك (8 حروف على الأقل).", newPass: "كلمة السر الجديدة", newPass2: "اكتبها تاني", savePass: "حفظ كلمة السر", passSaved: "اتغيّرت كلمة السر.", passDiff: "الكلمتين مش زي بعض.", sessionEnded: "الجلسة خلصت علشان أمانك. سجّل دخولك تاني.", linkOld: "رابط الاستعادة انتهى أو اتستخدم قبل كده. اطلب رابط جديد من «نسيت كلمة السر».",
  staffAccount: "ده حساب إدارة أو IT. استخدم برنامج المدرس على الكمبيوتر.", loading: "جارٍ التحميل…", retry: "إعادة المحاولة",
  classGrade: "الصف", tLead: "حصصك في الأسبوع من جداول الفصول اللي كتبتها الإدارة. للقراءة فقط، والدرجات والملفات لسه في برنامج المدرس على الكمبيوتر.", tCover: "حصص بديل ليك", tFor: "بدل", tNone: "لسه مفيش حصص باسمك", tNoneHint: "الإدارة بتكتب اسمك في جداول الفصول، وهتظهر هنا أول ما تتحفظ. اسمك لازم يكون مكتوب زي ما هو في حسابك.", tOld: "سيرفر المدرسة محتاج تحديث عشان يعرض حصصك. كلّم الإدارة.",
  // roles and account
  parent: "ولي الأمر", student: "الطالب", teacher: "المدرس", admin: "الإدارة", parentAcc: "حساب ولي الأمر", studentAcc: "حساب الطالب",
  account: "حسابي", signedAs: "داخل بحساب", out: "تسجيل الخروج", lang: "English", children: "الأبناء", myself: "بياناتي",
  addKid: "ربط ابن أو ابنة بكود", addKidText: "لو عندك ابن تاني في المدرسة، اكتب كوده هنا.", add: "إضافة", noKids: "لسه ما فيش طالب مربوط بحسابك. اكتب الكود اللي المدرسة سلّمته لك.",
  // navigation
  home: "الرئيسية", study: "الدراسة", talk: "التواصل", week: "هذا الأسبوع", files: "الملفات", grades: "الدرجات", messages: "الرسائل", news: "الإعلانات",
  // dates
  term: "الفصل الدراسي", wk: "الأسبوع", latest: "الأحدث", general: "ملفات عامة", allKinds: "الكل", files_n: "ملف", news_n: "إعلان",
  // home
  hello: "أهلًا", following: "بتتابع", classWord: "الفصل", seeAll: "عرض الكل", open: "فتح",
  homeWeek: "الأسبوع الحالي", homeFiles: "آخر الملفات", homeNews: "آخر الإعلانات", homeTalk: "الرسائل", unread: "غير مقروءة", noUnread: "مفيش رسائل جديدة.", startTalk: "ابدأ محادثة مع مدرس",
  // study
  homework: "الواجبات", material: "مواد إضافية", quizzes: "تنبيهات الكويزات", noWeek: "خطة الأسبوع لسه ما اتنشرتش.", weekFiles: "ملفات الأسبوع", pickWeek: "اختر الأسبوع",
  noFiles: "مفيش ملفات متاحة دلوقتي.", noFilesWeek: "مفيش ملفات في الأسبوع ده.", results: "النتيجة", noResults: "النتيجة النهائية لسه مش متاحة", noResultsHint: "هتظهر هنا لما إدارة المدرسة تنشرها.", resultOf: "نتيجة", resSubject: "المادة", termWork: "أعمال الترم", finalMark: "النهائي", totalMark: "المجموع", gradeWord: "التقدير", overallAvg: "المتوسط العام", printPdf: "طباعة / حفظ PDF", noGrades: "مفيش درجات متسجلة لسه.", thisYear: "السنة دي", allNews: "كل الإعلانات", noNews: "مفيش إعلانات حاليًا.",
  kind: { presentation: "عرض تقديمي", quiz: "كويز", revision: "مراجعة", link: "رابط", other: "ملف", message: "رسالة من المدرس" },
  items: { Behavior: "السلوك", Attendance: "الحضور", Classwork: "شغل الفصل", Homework: "الواجب", Quiz: "الكويز", "Quiz Score": "درجة الكويز", Total: "المجموع" }, total: "المجموع", itemCol: "البند",
  // messages
  newMsg: "رسالة جديدة", chooseTeacher: "اختر المدرس", noTeachers: "لسه مفيش مدرسين متسجلين لفصل الطالب.", noThreads: "لسه ما فيش محادثات.", noThreadsText: "اضغط «رسالة جديدة» عشان تكلم أحد المدرسين.",
  talkParent: "محادثة ولي الأمر", talkStudent: "محادثة الطالب", talkParentNote: "ولي الأمر (الأب والأم معًا) مع المدرس", talkStudentNote: "الطالب مع المدرس",
  offlineCopy: "مفيش نت دلوقتي — بتشوف آخر نسخة اتحفظت. هتتحدث لوحدها.", sending: "جاري الإرسال…", sendFailRetry: "ماتبعتتش — اضغط للمحاولة تاني", newMsgs: "رسايل جديدة", newMsgToast: "وصلتك رسالة جديدة",
  readOnly: "دي محادثة {who}. تقدر تقراها بس.", writeHere: "اكتب رسالتك…", sendBtn: "إرسال", noMsgs: "لسه ما فيش رسائل. ابدأ بالسلام.", back: "رجوع",
  report: "إبلاغ", reportWhy: "سبب البلاغ (اختياري)", reportSend: "إرسال البلاغ", reportDone: "وصل البلاغ للإدارة.", reportAgain: "أنت بلّغت عن الرسالة دي قبل كده.", cancel: "إلغاء",
  watched: "إدارة المدرسة تقدر تراجع المحادثات للحماية. الرسائل نص فقط، وما بتتعدلش بعد الإرسال.", you: "أنت", sendFail: "الرسالة ما اتبعتتش. جرّب تاني.",
  // calendar and new
  noWeekHint: "الواجبات والمواد الإضافية وتنبيهات الكويزات هتظهر هنا أول ما المدرس ينشر خطة الأسبوع.", noFilesHint: "العروض والكويزات والمراجعات اللي المدرسين بيشاركوها هتظهر هنا.", noNewsHint: "إعلانات المدرسة ورحلاتها وتنبيهاتها هتظهر هنا.", noUnreadHint: "لما مدرس يراسلك أو يرد عليك هتلاقي الرسالة هنا.",
  settings: "الإعدادات", textSize: "حجم الكلام", sizeS: "صغير", sizeM: "عادي", sizeL: "كبير", sizeXL: "كبير جدًا", sizeHint: "الحجم بيتحفظ على الجهاز ده.", language: "اللغة",
  calPrev: "الشهر اللي قبله", calNext: "الشهر اللي بعده", startsOn: "بيبدأ يوم", endsOn: "بينتهي", dayEmpty: "مفيش مواعيد في اليوم ده.", nothingNext: "مفيش مواعيد جاية.", weeksWord: "أسبوع", legendNow: "الأسبوع الحالي", legendPast: "أسابيع عدّت",
  calendar: "التقويم", comingUp: "قريبًا في المدرسة", today: "النهارده", tomorrow: "بكرة", inDays: "بعد {n} يوم", noTerm: "إحنا دلوقتي بين فصلين دراسيين أو في الإجازة.", calKind: { holiday: "إجازة", exam: "امتحانات ومراجعة", start: "بداية الدراسة", event: "فعالية" },
  calNote: "ده تقويم المدرسة. المواعيد ممكن تتغير، والمدرسة بتعلن أي تغيير في الإعلانات.", newWord: "جديد",
  timetable: "جدول الحصص", ttNone: "جدول الفصل لسه مش موجود", ttNoneHint: "الإدارة هتكتبه وهيظهر هنا أول ما يتحفظ.", ttFree: "فاضية", ttNow: "دلوقتي", ttCancelled: "اتلغت", ttMovedTo: "اتنقلت للحصة", ttMovedFrom: "اتنقلت من الحصة", ttCover: "حصة تغطية", ttPeriod: "الحصة", ttAll: "الأسبوع كله",
  days: { Sunday: "الأحد", Monday: "الاثنين", Tuesday: "الثلاثاء", Wednesday: "الأربعاء", Thursday: "الخميس", Friday: "الجمعة", Saturday: "السبت" },
  forWho: "لـ", textOnly: "نص فقط", chars: "حرف",
  // the school's public page (js/landing.js). Every string of that page is here, keys start with lp_
  lp_title: "دار لقمان الدولية | DLIS",
  lp_desc: "مدرسة دار لقمان الدولية في المقطم، القاهرة: قسم التكامل وقسم التعليم، منهج أمريكي ومنهج منتسوري، وخطة فردية لكل طالب.",
  // the school in pictures (js/landing.js, the files in portal/assets/campus/)
  };
const en = {
  app: "Family portal", school: "Dar Lokman International School",
  login: "Sign in", signup: "Create account", email: "Email", pass: "Password", code: "Activation code from the school", codeHint: "Type the code the school gave you, and choose above whether it is the parent code or the student code.", codeFor: "Whose code is it", asParent: "Parent", asStudent: "Student",
  enterHint: "Enter sends · Shift+Enter for a new line",
  homeLatestPlan: "latest plan the teachers published",
  showPw: "Show password", hidePw: "Hide password", needEmail: "Type your email first, then tap “Forgot password”.", wait: "Please wait…",
  haveAcc: "I have an account", noAcc: "First time? Create an account", forgot: "Forgot password", sent: "If the account exists, a link was sent to your email.", pw8: "The password must be at least 8 characters.",
  welcomeTitle: "Welcome to the family portal", welcomeText: "Grades, files, the week plan and messages with teachers, in one place.",
  disabled: "This account was taken away by the school. Ask the administration.", unconfirmed: "This email is not confirmed yet. Ask the school to confirm it.", rate: "The server sent too many emails. Wait an hour and try again.", badLogin: "The email or password is not right.",
  expiredCode: "This code has expired (a code works for one month from the day it was printed). Ask the school for a new one.", locked: "Too many wrong codes, so this account is locked to protect it. Ask the school to unlock it.", badCode: "The code is wrong, already used, or not the kind you chose (parent or student). Ask the school for a new one if needed.", net: "Could not reach the server. Check the internet.", notSet: "The portal is not set up yet (server address missing).",
  newPassTitle: "Choose a new password", newPassLead: "Choose a new password for your account (at least 8 characters).", newPass: "New password", newPass2: "Type it again", savePass: "Save password", passSaved: "Your password was changed.", passDiff: "The two passwords are not the same.", sessionEnded: "Your session ended for your security. Please sign in again.", linkOld: "The reset link has expired or was already used. Ask for a new one with “Forgot password”.",
  staffAccount: "This is an administration or IT account. Use the teacher program on the computer.", loading: "Loading…", retry: "Try again",
  classGrade: "Grade", tLead: "Your week, taken from the class timetables the administration wrote. Read only; marks and files are still in the teacher program on the computer.", tCover: "Cover lessons for you", tFor: "for", tNone: "No lessons with your name yet", tNoneHint: "The administration writes your name in the class timetables, and they appear here once saved. Your name there must be written as it is on your account.", tOld: "The school server needs an update to show your lessons. Tell the administration.",
  parent: "Parent", student: "Student", teacher: "Teacher", admin: "School office", parentAcc: "Parent account", studentAcc: "Student account",
  account: "My account", signedAs: "Signed in as", out: "Sign out", lang: "العربية", children: "Children", myself: "My details",
  addKid: "Link a child with a code", addKidText: "If you have another child at the school, type their code here.", add: "Add", noKids: "No student is linked to your account yet. Type the code the school gave you.",
  home: "Home", study: "Study", talk: "Talk", week: "This week", files: "Files", grades: "Grades", messages: "Messages", news: "Announcements",
  term: "Term", wk: "Week", latest: "Latest", general: "General files", allKinds: "All", files_n: "files", news_n: "items",
  hello: "Hello", following: "Following", classWord: "Class", seeAll: "See all", open: "Open",
  homeWeek: "Current week", homeFiles: "Latest files", homeNews: "Latest announcements", homeTalk: "Messages", unread: "unread", noUnread: "No new messages.", startTalk: "Start a conversation with a teacher",
  homework: "Homework", material: "Extra material", quizzes: "Quiz alerts", noWeek: "The week plan is not published yet.", weekFiles: "This week's files", pickWeek: "Pick the week",
  noFiles: "Nothing shared right now.", noFilesWeek: "No files in this week.", results: "Result", noResults: "The final result is not available yet", noResultsHint: "It will appear here when the school administration publishes it.", resultOf: "Result of", resSubject: "Subject", termWork: "Term work", finalMark: "Final", totalMark: "Total", gradeWord: "Grade", overallAvg: "Overall average", printPdf: "Print / Save as PDF", noGrades: "No grades yet.", thisYear: "This year", allNews: "All announcements", noNews: "No announcements right now.",
  kind: { presentation: "Presentation", quiz: "Quiz", revision: "Revision", link: "Link", other: "File", message: "Message from the teacher" },
  items: { Behavior: "Behavior", Attendance: "Attendance", Classwork: "Classwork", Homework: "Homework", Quiz: "Quiz", "Quiz Score": "Quiz score", Total: "Total" }, total: "Total", itemCol: "Item",
  newMsg: "New message", chooseTeacher: "Choose the teacher", noTeachers: "No teachers are registered for the student's class yet.", noThreads: "No conversations yet.", noThreadsText: "Press “New message” to talk to a teacher.",
  talkParent: "Parent conversation", talkStudent: "Student conversation", talkParentNote: "The parents (father and mother together) with the teacher", talkStudentNote: "The student with the teacher",
  offlineCopy: "No internet right now — this is the last saved copy. It updates by itself.", sending: "Sending…", sendFailRetry: "Not sent — tap to try again", newMsgs: "New messages", newMsgToast: "You have a new message",
  readOnly: "This is the {who} conversation. You can read it only.", writeHere: "Write your message…", sendBtn: "Send", noMsgs: "No messages yet. Start by saying hello.", back: "Back",
  report: "Report", reportWhy: "Reason (optional)", reportSend: "Send report", reportDone: "The report reached the school office.", reportAgain: "You already reported this message.", cancel: "Cancel",
  watched: "The school office can review conversations for safety. Messages are text only and cannot be edited after sending.", you: "You", sendFail: "The message was not sent. Try again.",
  noWeekHint: "Homework, extra material and quiz alerts appear here as soon as the teacher publishes the week plan.", noFilesHint: "Presentations, quizzes and revision sheets the teachers share appear here.", noNewsHint: "School announcements, trips and reminders appear here.", noUnreadHint: "When a teacher writes to you or replies, the message appears here.",
  settings: "Settings", textSize: "Text size", sizeS: "Small", sizeM: "Normal", sizeL: "Large", sizeXL: "Extra large", sizeHint: "The size is kept on this device.", language: "Language",
  calPrev: "Previous month", calNext: "Next month", startsOn: "Starts on", endsOn: "ends", dayEmpty: "Nothing on this day.", nothingNext: "Nothing coming up.", weeksWord: "weeks", legendNow: "This week", legendPast: "Past weeks",
  calendar: "Calendar", comingUp: "Coming up at school", today: "Today", tomorrow: "Tomorrow", inDays: "in {n} days", noTerm: "We are between terms or on holiday right now.", calKind: { holiday: "Holiday", exam: "Exams and revision", start: "Term starts", event: "Event" },
  calNote: "This is the school calendar. Dates can change, and the school announces any change in Announcements.", newWord: "New",
  timetable: "Timetable", ttNone: "The class timetable is not here yet", ttNoneHint: "The administration will write it, and it will appear here as soon as it is saved.", ttFree: "Free", ttNow: "Now", ttCancelled: "Cancelled", ttMovedTo: "Moved to period", ttMovedFrom: "Moved from period", ttCover: "Cover lesson", ttPeriod: "Period", ttAll: "Whole week",
  days: { Sunday: "Sunday", Monday: "Monday", Tuesday: "Tuesday", Wednesday: "Wednesday", Thursday: "Thursday", Friday: "Friday", Saturday: "Saturday" },
  forWho: "To", textOnly: "Text only", chars: "chars",
  // the school's public page (js/landing.js). Every string of that page is here, keys start with lp_
  lp_title: "Dar Lokman International School | DLIS",
  lp_desc: "Dar Lokman International School in Mokattam, Cairo. Integration and education sections, an American curriculum with Montessori, and an individual plan for every student.",
  // the school in pictures (js/landing.js, the files in portal/assets/campus/)
  };
state.dict.ar = ar; state.dict.en = en;
