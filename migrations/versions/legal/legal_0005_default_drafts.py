"""legal default drafts: a first draft of every document series that has none.

Revision ID: legal_0005
Revises: legal_0004
Create Date: 2026-11-30 10:00:00.000000

Every series (kind, app scope) that has neither a draft nor a published version
gets a DRAFT in uz, ru and en. Nothing is published: an administrator publishes a
draft after a lawyer has reviewed it and filled the operator placeholders
(<OPERATOR_LEGAL_NAME>, <OPERATOR_ADDRESS>, <OPERATOR_INN>, <CONTACT_EMAIL>,
<DATA_LOCATION>, <DPO_CONTACT>). A series that already has any row is left alone,
so the upgrade never overwrites an administrator's text and may run again.
The texts are frozen here on purpose; later wording changes go through the admin
editor, not through migrations.
"""

import json
from collections.abc import Sequence

from alembic import op
from sqlalchemy import text
from uuid_utils.compat import uuid7

# revision identifiers, used by Alembic.
revision: str = "legal_0005"
down_revision: str | Sequence[str] | None = "legal_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRECEDENCE = {
    "ru": "При расхождении языковых версий настоящего документа преимущественную "
    "силу имеет версия на русском языке.",
    "uz": "Ushbu hujjatning til versiyalari oʻrtasida tafovut boʻlsa, rus tilidagi "
    "versiya ustun kuchga ega.",
    "en": "If the language versions of this document differ, the Russian version "
    "prevails. This English text is a courtesy translation.",
}

OPERATOR = {
    "ru": (
        "**Оператор:** <OPERATOR_LEGAL_NAME>, ИНН <OPERATOR_INN>, адрес: "
        "<OPERATOR_ADDRESS>. Контакты: <CONTACT_EMAIL>. Ответственный за обработку "
        "персональных данных: <DPO_CONTACT>."
    ),
    "uz": (
        "**Operator:** <OPERATOR_LEGAL_NAME>, STIR <OPERATOR_INN>, manzil: "
        "<OPERATOR_ADDRESS>. Aloqa: <CONTACT_EMAIL>. Shaxsga doir maʼlumotlarga "
        "ishlov berish uchun masʼul shaxs: <DPO_CONTACT>."
    ),
    "en": (
        "**Operator:** <OPERATOR_LEGAL_NAME>, taxpayer ID <OPERATOR_INN>, address: "
        "<OPERATOR_ADDRESS>. Contact: <CONTACT_EMAIL>. Person responsible for "
        "personal data processing: <DPO_CONTACT>."
    ),
}


def _body(locale: str, sections: str) -> str:
    return f"{OPERATOR[locale]}\n\n{sections.strip()}\n\n---\n\n{PRECEDENCE[locale]}\n"


PRIVACY = {
    "title": {
        "ru": "Политика обработки персональных данных",
        "uz": "Shaxsga doir maʼlumotlarga ishlov berish siyosati",
        "en": "Personal Data Processing Policy",
    },
    "ru": """
## 1. Общие положения

Настоящая политика описывает, какие персональные данные оператор обрабатывает на
образовательной платформе академического лицея (веб-приложения, Telegram-бот,
почтовые уведомления), с какой целью, как долго и какие права есть у субъекта.
Обработка ведётся в соответствии с Законом Республики Узбекистан «О персональных
данных» (ЗРУ-547 от 2 июля 2019 года) и иными применимыми актами.

## 2. Какие данные мы обрабатываем

- **Учётная запись:** имя, фамилия, адрес электронной почты, идентификатор
  Telegram (если пользователь связал бот), роль, класс или группа, фото профиля,
  язык и настройки уведомлений.
- **Учебные данные:** оценки, посещаемость, результаты промежуточного контроля (ПК)
  и итогового контроля (ИК), прохождение курсов, выданные сертификаты, выдачи книг
  в библиотеке, загруженные файлы, карточки, конспекты и блокноты.
- **Проход в здание:** биометрический шаблон лица и журнал проходов (см. отдельное
  согласие на обработку биометрических данных).
- **Работа с ИИ-помощником:** сообщения в чатах, материалы блокнотов и учёт
  обращений к моделям (см. отдельный документ об ИИ).
- **Технические данные:** IP-адрес и сведения о браузере при принятии документов,
  журналы безопасности и аудита действий администраторов.

## 3. Цели обработки

Организация учебного процесса, ведение школьных записей, доступ в здание,
работа учебных сервисов и ИИ-помощника, уведомления по электронной почте и в
Telegram, обеспечение безопасности и исполнение обязанностей, установленных
законодательством.

## 4. Несовершеннолетние

Большинство пользователей — учащиеся лицея, в том числе несовершеннолетние.
Если учащемуся не исполнилось 18 лет, документы принимаются с подтверждением
родителя или иного законного представителя; платформа запрашивает такое
подтверждение у каждой учётной записи, не относящейся к сотрудникам.

## 5. Передача третьим лицам

- Провайдеры моделей ИИ через сервис OpenRouter получают текст запросов к
  ИИ-помощнику и обрабатываемые материалы.
- Сервис Exa получает поисковые запросы, когда помощник ищет в интернете.
- Сообщения доставляются через Telegram и почтовые серверы.
- Отчёты об ошибках веб-приложений отправляются без имени пользователя, IP-адреса,
  cookie и параметров адреса.

Часть этих сервисов может находиться за пределами Республики Узбекистан
(трансграничная передача). Базы данных с персональными данными граждан
Республики Узбекистан хранятся в соответствии с требованием о локализации
(статья 27¹ Закона): <DATA_LOCATION>.

## 6. Cookie и локальное хранилище

Платформа использует необходимые cookie: HttpOnly-cookie с токеном обновления
сеанса для каждого приложения (до 90 дней), cookie входа в единую учётную запись
(до 365 дней, если выбрано «запомнить устройство») и служебную cookie коротких
ссылок. В локальном хранилище браузера сохраняются язык, тема оформления,
настройки чтения и состояние интерфейса. Рекламные cookie не используются.
Удаление cookie завершает сеанс.

## 7. Сроки хранения и удаление

Данные хранятся, пока действует учётная запись и пока они нужны для целей
обработки. Пользователь может запросить удаление учётной записи; в течение 30 дней
её можно восстановить входом в систему, после чего данные удаляются. Школьные
записи (например, оценки), которые лицей обязан хранить, остаются, а учётная
запись обезличивается. Учёт обращений к моделям ИИ хранится до 400 дней и после
удаления учётной записи остаётся без привязки к пользователю. Сохранённые
результаты веб-поиска хранятся до 183 дней.

## 8. Права субъекта

Субъект вправе получать сведения о своих данных и выгрузку данных, требовать их
исправления, отзывать согласие и требовать удаления в пределах, установленных
законом. Запросы направляются на <CONTACT_EMAIL> или ответственному лицу
<DPO_CONTACT>.

## 9. Изменения

Новая редакция публикуется на платформе; пользователи принимают её при следующем
входе.
""",
    "uz": """
## 1. Umumiy qoidalar

Ushbu siyosat operator akademik litseyning taʼlim platformasida (veb-ilovalar,
Telegram-bot, pochta xabarnomalari) qanday shaxsga doir maʼlumotlarga, qanday
maqsadda va qancha muddat ishlov berishini hamda subyektning huquqlarini
tavsiflaydi. Ishlov berish Oʻzbekiston Respublikasining «Shaxsga doir
maʼlumotlar toʻgʻrisida»gi Qonuni (2019-yil 2-iyuldagi OʻRQ-547) va boshqa
tegishli hujjatlarga muvofiq amalga oshiriladi.

## 2. Qanday maʼlumotlarga ishlov beramiz

- **Hisob qaydnomasi:** ism, familiya, elektron pochta manzili, Telegram
  identifikatori (foydalanuvchi botni bogʻlagan boʻlsa), rol, sinf yoki guruh,
  profil surati, til va xabarnoma sozlamalari.
- **Oʻquv maʼlumotlari:** baholar, davomat, oraliq nazorat (ПК) va yakuniy nazorat
  (ИК) natijalari, kurslarni oʻzlashtirish, berilgan sertifikatlar, kutubxonadan
  olingan kitoblar, yuklangan fayllar, kartochkalar, konspektlar va bloknotlar.
- **Binoga kirish:** yuzning biometrik shabloni va kirish jurnali (biometrik
  maʼlumotlarga ishlov berishga alohida rozilikka qarang).
- **AI-yordamchi bilan ishlash:** chatlardagi xabarlar, bloknot materiallari va
  modellarga murojaatlar hisobi (AI haqidagi alohida hujjatga qarang).
- **Texnik maʼlumotlar:** hujjatlar qabul qilinganda IP-manzil va brauzer haqidagi
  maʼlumotlar, xavfsizlik jurnallari va administratorlar harakatlari auditi.

## 3. Ishlov berish maqsadlari

Oʻquv jarayonini tashkil etish, maktab yozuvlarini yuritish, binoga kirish,
oʻquv xizmatlari va AI-yordamchining ishlashi, elektron pochta va Telegram
orqali xabarnomalar, xavfsizlikni taʼminlash hamda qonunchilikda belgilangan
majburiyatlarni bajarish.

## 4. Voyaga yetmaganlar

Foydalanuvchilarning aksariyati litsey oʻquvchilari, jumladan voyaga
yetmaganlardir. Oʻquvchi 18 yoshga toʻlmagan boʻlsa, hujjatlar ota-onasi yoki
boshqa qonuniy vakilining tasdigʻi bilan qabul qilinadi; platforma bunday
tasdiqni xodim boʻlmagan har bir hisob qaydnomasidan soʻraydi.

## 5. Uchinchi shaxslarga uzatish

- OpenRouter xizmati orqali AI modellari provayderlari AI-yordamchiga
  soʻrovlar matnini va ishlov berilayotgan materiallarni oladi.
- Yordamchi internetda qidirganda Exa xizmati qidiruv soʻrovlarini oladi.
- Xabarlar Telegram va pochta serverlari orqali yetkaziladi.
- Veb-ilovalardagi xatolar haqidagi hisobotlar foydalanuvchi ismi, IP-manzil,
  cookie va manzil parametrlarisiz yuboriladi.

Bu xizmatlarning bir qismi Oʻzbekiston Respublikasidan tashqarida joylashgan
boʻlishi mumkin (transchegaraviy uzatish). Oʻzbekiston Respublikasi
fuqarolarining shaxsga doir maʼlumotlari bazalari lokalizatsiya talabiga
(Qonunning 27¹-moddasi) muvofiq saqlanadi: <DATA_LOCATION>.

## 6. Cookie va lokal xotira

Platforma zarur cookie fayllardan foydalanadi: har bir ilova uchun seansni
yangilash tokeni saqlanadigan HttpOnly cookie (90 kungacha), yagona hisob
qaydnomasiga kirish cookie fayli («qurilmani eslab qolish» tanlansa, 365
kungacha) va qisqa havolalarning xizmat cookie fayli. Brauzerning lokal
xotirasida til, mavzu, oʻqish sozlamalari va interfeys holati saqlanadi.
Reklama cookie fayllaridan foydalanilmaydi. Cookie fayllarini oʻchirish seansni
yakunlaydi.

## 7. Saqlash muddatlari va oʻchirish

Maʼlumotlar hisob qaydnomasi amal qilguncha va ishlov berish maqsadlari uchun
kerak boʻlguncha saqlanadi. Foydalanuvchi hisob qaydnomasini oʻchirishni
soʻrashi mumkin; 30 kun ichida tizimga kirib uni tiklash mumkin, shundan soʻng
maʼlumotlar oʻchiriladi. Litsey saqlashi shart boʻlgan maktab yozuvlari
(masalan, baholar) qoladi, hisob qaydnomasi esa shaxssizlantiriladi. AI
modellariga murojaatlar hisobi 400 kungacha saqlanadi va hisob qaydnomasi
oʻchirilgandan keyin foydalanuvchiga bogʻlanmagan holda qoladi. Saqlangan
veb-qidiruv natijalari 183 kungacha saqlanadi.

## 8. Subyektning huquqlari

Subyekt oʻz maʼlumotlari haqida maʼlumot va maʼlumotlar eksportini olish,
ularni tuzatishni talab qilish, rozilikni qaytarib olish va qonunda belgilangan
doirada oʻchirishni talab qilish huquqiga ega. Soʻrovlar <CONTACT_EMAIL> manziliga
yoki masʼul shaxs <DPO_CONTACT>ga yuboriladi.

## 9. Oʻzgartirishlar

Yangi tahrir platformada eʼlon qilinadi; foydalanuvchilar uni navbatdagi kirishda
qabul qiladi.
""",
    "en": """
## 1. General

This policy describes which personal data the operator processes on the
academic lyceum's learning platform (web apps, Telegram bot, email
notifications), for what purpose, for how long, and the data subject's rights.
Processing follows the Law of the Republic of Uzbekistan "On Personal Data"
(No. ZRU-547 of 2 July 2019) and other applicable law.

## 2. Data we process

- **Account:** first and last name, email address, Telegram ID (if the user
  linked the bot), role, class or group, profile photo, language and
  notification settings.
- **Academic data:** grades, attendance, interim (ПК) and final (ИК) assessment
  results, course progress, issued certificates, library loans, uploaded files,
  flashcards, notes and notebooks.
- **Building entry:** a biometric face template and a passage log (see the
  separate biometric consent).
- **AI assistant:** chat messages, notebook materials and a ledger of model
  calls (see the separate AI document).
- **Technical data:** IP address and browser details when documents are
  accepted, security logs and an audit trail of administrator actions.

## 3. Purposes

Running the educational process, keeping school records, building access,
operating the learning services and the AI assistant, email and Telegram
notifications, security, and duties set by law.

## 4. Minors

Most users are lyceum students, many of them minors. If a student is under 18,
documents are accepted with the confirmation of a parent or other legal
guardian; the platform asks every non-staff account for that confirmation.

## 5. Disclosure to third parties

- AI model providers, reached through OpenRouter, receive the text of requests
  to the AI assistant and the materials it processes.
- Exa receives search queries when the assistant searches the web.
- Messages are delivered through Telegram and mail servers.
- Web app error reports are sent without the user's name, IP address, cookies
  or URL parameters.

Some of these services may be located outside the Republic of Uzbekistan
(cross-border transfer). Databases with personal data of citizens of the
Republic of Uzbekistan are stored according to the localisation requirement
(Article 27¹ of the Law): <DATA_LOCATION>.

## 6. Cookies and local storage

The platform uses necessary cookies only: an HttpOnly cookie with each app's
session refresh token (up to 90 days), a single sign-on cookie (up to 365 days
if "remember this device" is chosen) and a service cookie for short links. The
browser's local storage keeps the language, theme, reading settings and
interface state. No advertising cookies are used. Deleting cookies ends the
session.

## 7. Retention and deletion

Data is kept while the account exists and as long as the purposes require.
A user may request account deletion; for 30 days the account can be restored by
signing in, after which the data is deleted. School records the lyceum must
keep (such as grades) remain while the account is anonymised. The ledger of AI
model calls is kept for up to 400 days and remains without a link to the user
after deletion. Stored web search results are kept for up to 183 days.

## 8. Your rights

You may obtain information about your data and an export of it, have it
corrected, withdraw consent and request deletion within the limits of the law.
Send requests to <CONTACT_EMAIL> or to the responsible person <DPO_CONTACT>.

## 9. Changes

A new version is published on the platform; users accept it at their next
sign-in.
""",
}

TERMS = {
    "title": {
        "ru": "Пользовательское соглашение",
        "uz": "Foydalanuvchi kelishuvi",
        "en": "Terms of Use",
    },
    "ru": """
## 1. Предмет

Соглашение регулирует использование образовательной платформы академического
лицея: веб-приложений, Telegram-бота и связанных сервисов. Принимая соглашение,
пользователь подтверждает, что ознакомился с ним и с Политикой обработки
персональных данных. Если пользователю нет 18 лет, соглашение принимается с
подтверждением родителя или иного законного представителя.

## 2. Учётная запись

Учётные записи выдаёт лицей. Пользователь не передаёт доступ другим лицам,
хранит в тайне данные для входа и сообщает о подозрении на взлом по адресу
<CONTACT_EMAIL>.

## 3. Правила использования

Запрещается: выдавать себя за другое лицо; загружать незаконные,
оскорбительные материалы или материалы, нарушающие чужие права; обходить
ограничения доступа и лимиты; нарушать работу платформы; использовать
ИИ-помощника для нарушения учебной честности или правил лицея.

## 4. Материалы

Учебные материалы принадлежат лицею или их правообладателям и предоставляются
только для обучения. Пользователь сохраняет права на свои материалы и
предоставляет лицею право хранить и обрабатывать их для работы платформы.

## 5. ИИ-помощник

Ответы ИИ могут быть неточными и не заменяют учителя. Порядок обработки данных
описан в документе об использовании ИИ. Для ИИ-функций действуют лимиты,
которые устанавливает администрация.

## 6. Ограничение и прекращение доступа

Лицей может ограничить доступ при нарушении соглашения или правил лицея.
Пользователь может запросить удаление учётной записи в настройках; порядок
удаления описан в Политике обработки персональных данных.

## 7. Ответственность

Платформа предоставляется в том виде, в каком она есть. Лицей стремится к её
бесперебойной работе, но не гарантирует отсутствие сбоев.

## 8. Изменения и применимое право

Новая редакция публикуется на платформе и принимается при следующем входе.
Соглашение регулируется законодательством Республики Узбекистан.
""",
    "uz": """
## 1. Predmet

Kelishuv akademik litseyning taʼlim platformasidan — veb-ilovalar, Telegram-bot
va tegishli xizmatlardan foydalanishni tartibga soladi. Kelishuvni qabul qilib,
foydalanuvchi u bilan va Shaxsga doir maʼlumotlarga ishlov berish siyosati
bilan tanishganini tasdiqlaydi. Foydalanuvchi 18 yoshga toʻlmagan boʻlsa,
kelishuv ota-onasi yoki boshqa qonuniy vakilining tasdigʻi bilan qabul
qilinadi.

## 2. Hisob qaydnomasi

Hisob qaydnomalarini litsey beradi. Foydalanuvchi kirish huquqini boshqa
shaxslarga bermaydi, kirish maʼlumotlarini sir saqlaydi va buzib kirishga
shubha boʻlsa <CONTACT_EMAIL> manziliga xabar beradi.

## 3. Foydalanish qoidalari

Quyidagilar taqiqlanadi: oʻzini boshqa shaxs sifatida koʻrsatish; noqonuniy,
haqoratli yoki boshqalarning huquqlarini buzadigan materiallarni yuklash;
kirish cheklovlari va limitlarni chetlab oʻtish; platforma ishini buzish;
AI-yordamchidan akademik halollikni yoki litsey qoidalarini buzish uchun
foydalanish.

## 4. Materiallar

Oʻquv materiallari litseyga yoki ularning huquq egalariga tegishli boʻlib,
faqat oʻqish uchun taqdim etiladi. Foydalanuvchi oʻz materiallariga boʻlgan
huquqlarni saqlab qoladi va litseyga platforma ishlashi uchun ularni saqlash va
ularga ishlov berish huquqini beradi.

## 5. AI-yordamchi

AI javoblari notoʻgʻri boʻlishi mumkin va oʻqituvchining oʻrnini bosmaydi.
Maʼlumotlarga ishlov berish tartibi AI dan foydalanish haqidagi hujjatda
bayon etilgan. AI funksiyalari uchun maʼmuriyat belgilaydigan limitlar amal
qiladi.

## 6. Kirishni cheklash va tugatish

Kelishuv yoki litsey qoidalari buzilganda litsey kirishni cheklashi mumkin.
Foydalanuvchi sozlamalarda hisob qaydnomasini oʻchirishni soʻrashi mumkin;
oʻchirish tartibi Shaxsga doir maʼlumotlarga ishlov berish siyosatida bayon
etilgan.

## 7. Javobgarlik

Platforma «boricha» taqdim etiladi. Litsey uning uzluksiz ishlashiga intiladi,
lekin nosozliklar boʻlmasligini kafolatlamaydi.

## 8. Oʻzgartirishlar va qoʻllaniladigan huquq

Yangi tahrir platformada eʼlon qilinadi va navbatdagi kirishda qabul qilinadi.
Kelishuv Oʻzbekiston Respublikasi qonunchiligi bilan tartibga solinadi.
""",
    "en": """
## 1. Subject

These terms govern the use of the academic lyceum's learning platform: its web
apps, Telegram bot and related services. By accepting them the user confirms
having read them and the Personal Data Processing Policy. If the user is under
18, the terms are accepted with the confirmation of a parent or other legal
guardian.

## 2. Account

Accounts are issued by the lyceum. Do not share access with others, keep your
sign-in details secret and report a suspected compromise to <CONTACT_EMAIL>.

## 3. Acceptable use

You must not impersonate others; upload unlawful or abusive material or
material that infringes others' rights; bypass access restrictions or limits;
disrupt the platform; or use the AI assistant to breach academic integrity or
the lyceum's rules.

## 4. Materials

Learning materials belong to the lyceum or their rights holders and are
provided for study only. You keep the rights to your own materials and allow
the lyceum to store and process them to run the platform.

## 5. AI assistant

AI answers may be inaccurate and do not replace a teacher. How data is
processed is described in the AI document. AI features are subject to limits
set by the administration.

## 6. Suspension and termination

The lyceum may restrict access if these terms or the lyceum's rules are
breached. You may request account deletion in the settings; the procedure is
described in the Personal Data Processing Policy.

## 7. Liability

The platform is provided as is. The lyceum aims for uninterrupted operation
but does not guarantee it.

## 8. Changes and governing law

A new version is published on the platform and accepted at the next sign-in.
These terms are governed by the law of the Republic of Uzbekistan.
""",
}

BIOMETRIC = {
    "title": {
        "ru": "Согласие на обработку биометрических данных",
        "uz": "Biometrik maʼlumotlarga ishlov berishga rozilik",
        "en": "Consent to Biometric Data Processing",
    },
    "ru": """
## 1. Что обрабатывается

Для прохода в здание лицея по лицу из фотографии субъекта вычисляется
биометрический шаблон лица (числовой вектор). Камера на входе передаёт снимок,
система сравнивает его с шаблонами и отмечает проход. Хранятся шаблон,
сведения о фотографии, по которой он получен, и журнал проходов (время и вход).

## 2. Цель

Только идентификация при входе в здание и ведение журнала проходов. Шаблон не
используется для других целей и не передаётся третьим лицам. Распознавание
выполняется на серверах оператора, без внешних облачных сервисов.

## 3. Хранение и удаление

Шаблон не выдаётся даже в выгрузке данных субъекта. При удалении учётной записи
шаблон и журнал проходов удаляются; статистика устройств остаётся без привязки
к человеку. Данные хранятся: <DATA_LOCATION>.

## 4. Добровольность и отзыв

Согласие добровольное. Его можно отозвать, написав на <CONTACT_EMAIL> или
ответственному лицу <DPO_CONTACT>; после отзыва шаблон удаляется, а проход в
здание осуществляется другим способом, установленным лицеем.

## 5. Несовершеннолетние

Если субъекту нет 18 лет, согласие даёт родитель или иной законный
представитель.

## 6. Основание

Согласие дано в соответствии с Законом Республики Узбекистан «О персональных
данных» (ЗРУ-547), который относит биометрические данные к данным, требующим
особой защиты.
""",
    "uz": """
## 1. Nimaga ishlov beriladi

Litsey binosiga yuz orqali kirish uchun subyekt suratidan yuzning biometrik
shabloni (raqamli vektor) hisoblab chiqiladi. Kirishdagi kamera suratni
uzatadi, tizim uni shablonlar bilan solishtiradi va kirishni qayd etadi.
Shablon, u olingan surat haqidagi maʼlumotlar va kirish jurnali (vaqt va kirish
joyi) saqlanadi.

## 2. Maqsad

Faqat binoga kirishda identifikatsiya qilish va kirish jurnalini yuritish.
Shablon boshqa maqsadlarda ishlatilmaydi va uchinchi shaxslarga berilmaydi.
Tanib olish tashqi bulutli xizmatlarsiz, operator serverlarida bajariladi.

## 3. Saqlash va oʻchirish

Shablon hatto subyekt maʼlumotlari eksportida ham berilmaydi. Hisob qaydnomasi
oʻchirilganda shablon va kirish jurnali oʻchiriladi; qurilmalar statistikasi
shaxsga bogʻlanmagan holda qoladi. Maʼlumotlar saqlanadigan joy:
<DATA_LOCATION>.

## 4. Ixtiyoriylik va qaytarib olish

Rozilik ixtiyoriy. Uni <CONTACT_EMAIL> manziliga yoki masʼul shaxs
<DPO_CONTACT>ga yozib qaytarib olish mumkin; shundan soʻng shablon oʻchiriladi,
binoga kirish esa litsey belgilagan boshqa usulda amalga oshiriladi.

## 5. Voyaga yetmaganlar

Subyekt 18 yoshga toʻlmagan boʻlsa, rozilikni ota-onasi yoki boshqa qonuniy
vakili beradi.

## 6. Asos

Rozilik biometrik maʼlumotlarni alohida himoya talab qiladigan maʼlumotlar
qatoriga kiritgan Oʻzbekiston Respublikasining «Shaxsga doir maʼlumotlar
toʻgʻrisida»gi Qonuniga (OʻRQ-547) muvofiq beriladi.
""",
    "en": """
## 1. What is processed

To enter the lyceum building by face, a biometric face template (a numeric
vector) is computed from the subject's photo. The entrance camera sends a
snapshot, the system compares it with the templates and records the passage.
The template, details of the photo it came from and a passage log (time and
entrance) are stored.

## 2. Purpose

Only identification at the building entrance and the passage log. The
template is not used for anything else and is not disclosed to third parties.
Recognition runs on the operator's servers without external cloud services.

## 3. Storage and deletion

The template is not included even in the subject's data export. When the
account is deleted, the template and the passage log are deleted; device
statistics remain without a link to the person. Storage location:
<DATA_LOCATION>.

## 4. Voluntary consent and withdrawal

Consent is voluntary. It can be withdrawn by writing to <CONTACT_EMAIL> or the
responsible person <DPO_CONTACT>; the template is then deleted and building
entry uses another method set by the lyceum.

## 5. Minors

If the subject is under 18, consent is given by a parent or other legal
guardian.

## 6. Legal basis

Consent is given under the Law of the Republic of Uzbekistan "On Personal
Data" (ZRU-547), which treats biometric data as requiring special protection.
""",
}

AI = {
    "title": {
        "ru": "Использование искусственного интеллекта",
        "uz": "Sunʼiy intellektdan foydalanish",
        "en": "Use of Artificial Intelligence",
    },
    "ru": """
## 1. Какие функции используют ИИ

ИИ-помощник в чатах и в Telegram, блокноты и созданные по ним материалы
(конспекты, карточки, тесты), помощь в учёбе и в поступлении в вузы.

## 2. Какие данные передаются

Для ответа текст запроса, история чата и выбранные материалы (файлы, страницы
блокнота) отправляются провайдерам языковых моделей через сервис OpenRouter.
Когда помощнику нужен поиск в интернете, поисковый запрос отправляется сервису
Exa; найденные страницы сохраняются до 183 дней и используются повторно.
Эти сервисы могут находиться за пределами Республики Узбекистан. Не вводите в
запросы чужие персональные данные и сведения, которые не нужны для учёбы.

## 3. Учёт обращений

Каждое обращение к модели записывается в журнал использования (функция, модель,
объём, время) для соблюдения лимитов и контроля расходов. Журнал хранится до 400
дней; после удаления учётной записи записи остаются без привязки к
пользователю. Обращения сотрудников не ограничиваются лимитами, но тоже
записываются.

## 4. Хранение

Чаты, проекты и файлы помощника хранятся до их удаления пользователем или
удаления учётной записи.

## 5. Ограничения

Ответы ИИ создаются автоматически, могут содержать ошибки и не являются
решением лицея, оценкой или официальной консультацией. Проверяйте важные
сведения. Использование ИИ должно соответствовать правилам учебной честности.

## 6. Несовершеннолетние

Если пользователю нет 18 лет, документ принимается с подтверждением родителя
или иного законного представителя.

## 7. Вопросы

<CONTACT_EMAIL>, ответственное лицо: <DPO_CONTACT>.
""",
    "uz": """
## 1. AI qaysi funksiyalarda ishlatiladi

Chatlar va Telegramdagi AI-yordamchi, bloknotlar va ular asosida yaratilgan
materiallar (konspektlar, kartochkalar, testlar), oʻqishda va oliygohlarga
kirishda yordam.

## 2. Qanday maʼlumotlar uzatiladi

Javob berish uchun soʻrov matni, chat tarixi va tanlangan materiallar (fayllar,
bloknot sahifalari) OpenRouter xizmati orqali til modellari provayderlariga
yuboriladi. Yordamchiga internetda qidirish kerak boʻlsa, qidiruv soʻrovi Exa
xizmatiga yuboriladi; topilgan sahifalar 183 kungacha saqlanadi va qayta
ishlatiladi. Bu xizmatlar Oʻzbekiston Respublikasidan tashqarida boʻlishi
mumkin. Soʻrovlarga boshqa shaxslarning maʼlumotlarini va oʻqish uchun kerak
boʻlmagan maʼlumotlarni kiritmang.

## 3. Murojaatlar hisobi

Modelga har bir murojaat limitlarga rioya qilish va xarajatlarni nazorat
qilish uchun foydalanish jurnaliga yoziladi (funksiya, model, hajm, vaqt).
Jurnal 400 kungacha saqlanadi; hisob qaydnomasi oʻchirilgandan keyin yozuvlar
foydalanuvchiga bogʻlanmagan holda qoladi. Xodimlarning murojaatlari limit
bilan cheklanmaydi, lekin ular ham yoziladi.

## 4. Saqlash

Yordamchining chatlari, loyihalari va fayllari foydalanuvchi ularni oʻchirguncha
yoki hisob qaydnomasi oʻchirilguncha saqlanadi.

## 5. Cheklovlar

AI javoblari avtomatik yaratiladi, xatolarni oʻz ichiga olishi mumkin va litsey
qarori, baho yoki rasmiy maslahat hisoblanmaydi. Muhim maʼlumotlarni tekshiring.
AI dan foydalanish akademik halollik qoidalariga mos boʻlishi kerak.

## 6. Voyaga yetmaganlar

Foydalanuvchi 18 yoshga toʻlmagan boʻlsa, hujjat ota-onasi yoki boshqa qonuniy
vakilining tasdigʻi bilan qabul qilinadi.

## 7. Savollar

<CONTACT_EMAIL>, masʼul shaxs: <DPO_CONTACT>.
""",
    "en": """
## 1. Features that use AI

The AI assistant in chats and in Telegram, notebooks and the materials made
from them (notes, flashcards, quizzes), study help and university admission
help.

## 2. Data that is sent

To answer, the request text, chat history and selected materials (files,
notebook pages) are sent to language model providers through OpenRouter. When
the assistant needs a web search, the query is sent to Exa; pages found are
stored for up to 183 days and reused. These services may be located outside
the Republic of Uzbekistan. Do not enter other people's personal data or
information not needed for study.

## 3. Usage ledger

Every model call is recorded in a usage ledger (feature, model, volume, time)
to enforce limits and control costs. The ledger is kept for up to 400 days;
after account deletion its entries remain without a link to the user. Staff
calls are not limited but are recorded too.

## 4. Storage

The assistant's chats, projects and files are kept until the user deletes them
or the account is deleted.

## 5. Limitations

AI answers are generated automatically, may contain errors and are not a
decision of the lyceum, a grade or official advice. Check important
information. AI use must follow the rules of academic integrity.

## 6. Minors

If the user is under 18, this document is accepted with the confirmation of a
parent or other legal guardian.

## 7. Questions

<CONTACT_EMAIL>, responsible person: <DPO_CONTACT>.
""",
}

ADMISSION_PRIVACY = {
    "title": {
        "ru": "Обработка персональных данных в сервисе поступления",
        "uz": "Qabul xizmatida shaxsga doir maʼlumotlarga ishlov berish",
        "en": "Personal Data in the Admission Service",
    },
    "ru": """
## 1. Назначение

Сервис помогает учащимся лицея готовиться к поступлению в вузы. Документ
дополняет общую Политику обработки персональных данных.

## 2. Какие данные обрабатываются

Профиль поступающего (интересы, направления, страны, цели), результаты
экзаменов, список вузов и сроки, задачи и календарь, эссе и отзывы на них,
загруженные документы и запросы транскриптов, найденные возможности, заметки
и переписка с консультантами, а также чаты с ИИ-помощником по поступлению.

## 3. Кто видит данные

Учащийся; назначенные сотрудники сервиса (консультанты, наставники, сотрудник
по транскриптам) в пределах своих задач; рецензенты эссе, которых пригласил
учащийся. Загруженные документы проверяются на вредоносный код и выдаются по
временным ссылкам.

## 4. ИИ и внешние сервисы

ИИ-функции отправляют нужные для ответа данные провайдерам моделей через
OpenRouter, а поисковые запросы — сервису Exa (см. документ об использовании
ИИ). Напоминания приходят по электронной почте и в Telegram. Данные о вузах
и возможностях берутся из открытых источников.

## 5. Хранение и удаление

Данные хранятся, пока действует учётная запись. При удалении учётной записи
данные сервиса удаляются по правилам общей Политики; журнал аудита действий
сотрудников сохраняется. Место хранения: <DATA_LOCATION>.

## 6. Несовершеннолетние и права

Если учащемуся нет 18 лет, документ принимается с подтверждением родителя или
иного законного представителя. Права субъекта и порядок обращения
(<CONTACT_EMAIL>, <DPO_CONTACT>) — как в общей Политике.
""",
    "uz": """
## 1. Vazifasi

Xizmat litsey oʻquvchilariga oliygohlarga kirishga tayyorlanishda yordam beradi.
Hujjat umumiy Shaxsga doir maʼlumotlarga ishlov berish siyosatini toʻldiradi.

## 2. Qanday maʼlumotlarga ishlov beriladi

Abituriyent profili (qiziqishlar, yoʻnalishlar, mamlakatlar, maqsadlar),
imtihon natijalari, oliygohlar roʻyxati va muddatlar, vazifalar va taqvim,
esselar va ularga fikrlar, yuklangan hujjatlar va transkript soʻrovlari,
topilgan imkoniyatlar, maslahatchilar bilan qaydlar va yozishmalar, shuningdek
qabul boʻyicha AI-yordamchi bilan chatlar.

## 3. Maʼlumotlarni kim koʻradi

Oʻquvchining oʻzi; tayinlangan xizmat xodimlari (maslahatchilar, murabbiylar,
transkriptlar boʻyicha xodim) oʻz vazifalari doirasida; oʻquvchi taklif qilgan
esse taqrizchilari. Yuklangan hujjatlar zararli kodga tekshiriladi va
vaqtinchalik havolalar orqali beriladi.

## 4. AI va tashqi xizmatlar

AI funksiyalari javob uchun kerakli maʼlumotlarni OpenRouter orqali modellar
provayderlariga, qidiruv soʻrovlarini esa Exa xizmatiga yuboradi (AI dan
foydalanish haqidagi hujjatga qarang). Eslatmalar elektron pochta va Telegram
orqali keladi. Oliygohlar va imkoniyatlar haqidagi maʼlumotlar ochiq
manbalardan olinadi.

## 5. Saqlash va oʻchirish

Maʼlumotlar hisob qaydnomasi amal qilguncha saqlanadi. Hisob qaydnomasi
oʻchirilganda xizmat maʼlumotlari umumiy Siyosat qoidalari boʻyicha oʻchiriladi;
xodimlar harakatlari audit jurnali saqlanib qoladi. Saqlash joyi:
<DATA_LOCATION>.

## 6. Voyaga yetmaganlar va huquqlar

Oʻquvchi 18 yoshga toʻlmagan boʻlsa, hujjat ota-onasi yoki boshqa qonuniy
vakilining tasdigʻi bilan qabul qilinadi. Subyekt huquqlari va murojaat tartibi
(<CONTACT_EMAIL>, <DPO_CONTACT>) umumiy Siyosatdagidek.
""",
    "en": """
## 1. Purpose

The service helps lyceum students prepare for university admission. This
document supplements the general Personal Data Processing Policy.

## 2. Data processed

The applicant profile (interests, fields, countries, goals), test scores, the
university list and deadlines, tasks and calendar, essays and reviews, uploaded
documents and transcript requests, saved opportunities, counsellor notes and
messages, and chats with the admission AI assistant.

## 3. Who sees the data

The student; assigned service staff (counsellors, mentors, the transcript
officer) within their tasks; essay reviewers the student invited. Uploaded
documents are scanned for malware and served through short-lived links.

## 4. AI and external services

AI features send the data needed for an answer to model providers through
OpenRouter and search queries to Exa (see the AI document). Reminders arrive by
email and Telegram. University and opportunity data comes from public sources.

## 5. Retention and deletion

Data is kept while the account exists. When the account is deleted, the
service's data is deleted under the general Policy; the audit trail of staff
actions is kept. Storage location: <DATA_LOCATION>.

## 6. Minors and rights

If the student is under 18, this document is accepted with the confirmation of
a parent or other legal guardian. Data subject rights and contacts
(<CONTACT_EMAIL>, <DPO_CONTACT>) are as in the general Policy.
""",
}

ADMISSION_TERMS = {
    "title": {
        "ru": "Условия использования сервиса поступления",
        "uz": "Qabul xizmatidan foydalanish shartlari",
        "en": "Admission Service Terms",
    },
    "ru": """
## 1. Предмет

Условия дополняют Пользовательское соглашение и действуют для сервиса
поступления: планирования поступления в вузы, эссе, документов, запросов
транскриптов и консультаций.

## 2. Обязанности учащегося

Учащийся указывает достоверные сведения о себе и своих результатах, сам
следит за сроками и требованиями вузов и сам подаёт заявки. Эссе должны быть
собственной работой учащегося; ИИ и рецензенты помогают, но не пишут за него.

## 3. Документы и транскрипты

Загружайте только свои документы и только для целей поступления. Запросы
транскриптов выполняются сотрудником лицея в порядке и сроки, установленные
лицеем.

## 4. Приглашения и отзывы

Учащийся сам решает, кого пригласить для отзыва на эссе, и может отозвать
доступ. Комментарии сотрудников и рецензентов носят рекомендательный характер.

## 5. Доступ к сервису

Доступ предоставляется учащимся, которым лицей открыл сервис, и назначенным
сотрудникам. Лицей может ограничить доступ при нарушении условий.

## 6. Контакты

<CONTACT_EMAIL>.
""",
    "uz": """
## 1. Predmet

Shartlar Foydalanuvchi kelishuvini toʻldiradi va qabul xizmati — oliygohlarga
kirishni rejalashtirish, esselar, hujjatlar, transkript soʻrovlari va
maslahatlar uchun amal qiladi.

## 2. Oʻquvchining majburiyatlari

Oʻquvchi oʻzi va natijalari haqida haqqoniy maʼlumot koʻrsatadi, oliygohlar
muddatlari va talablarini oʻzi kuzatib boradi va arizalarni oʻzi topshiradi.
Esselar oʻquvchining oʻz ishi boʻlishi kerak; AI va taqrizchilar yordam beradi,
lekin uning oʻrniga yozmaydi.

## 3. Hujjatlar va transkriptlar

Faqat oʻz hujjatlaringizni va faqat qabul maqsadida yuklang. Transkript
soʻrovlarini litsey xodimi litsey belgilagan tartib va muddatlarda bajaradi.

## 4. Takliflar va fikrlar

Esseni baholash uchun kimni taklif qilishni oʻquvchi oʻzi hal qiladi va
kirish huquqini qaytarib olishi mumkin. Xodimlar va taqrizchilarning izohlari
tavsiyaviy xususiyatga ega.

## 5. Xizmatdan foydalanish

Kirish huquqi litsey xizmatni ochgan oʻquvchilarga va tayinlangan xodimlarga
beriladi. Shartlar buzilganda litsey kirishni cheklashi mumkin.

## 6. Aloqa

<CONTACT_EMAIL>.
""",
    "en": """
## 1. Subject

These terms supplement the Terms of Use and apply to the admission service:
university admission planning, essays, documents, transcript requests and
counselling.

## 2. Student's duties

The student gives truthful information about themselves and their results,
tracks university deadlines and requirements and submits applications
themselves. Essays must be the student's own work; AI and reviewers help but do
not write them.

## 3. Documents and transcripts

Upload only your own documents and only for admission. Transcript requests are
handled by a lyceum officer in the order and time the lyceum sets.

## 4. Invitations and reviews

The student decides whom to invite to review an essay and may revoke access.
Comments from staff and reviewers are advisory.

## 5. Access

Access is given to students for whom the lyceum opened the service and to
assigned staff. The lyceum may restrict access if these terms are breached.

## 6. Contact

<CONTACT_EMAIL>.
""",
}

ADMISSION_DISCLAIMER = {
    "title": {
        "ru": "Оговорка об оценках и сведениях о вузах",
        "uz": "Baholar va oliygohlar haqidagi maʼlumotlar boʻyicha izoh",
        "en": "Disclaimer on Estimates and University Information",
    },
    "ru": """
## 1. Оценки шансов

Оценки шансов на поступление, соответствия вузу и прогнозы рассчитываются
автоматически по введённым данным и общедоступной статистике. Они носят
ориентировочный характер и не гарантируют зачисления.

## 2. Сведения о вузах

Сведения о вузах, сроках, стоимости, требованиях и возможностях собираются из
открытых источников и могут устареть или содержать ошибки. Перед подачей
заявки проверяйте их на официальном сайте вуза.

## 3. Ответы ИИ

Подсказки ИИ-помощника по поступлению создаются автоматически и могут быть
неточными; они не являются официальной консультацией.

## 4. Решения

Решение о зачислении принимает только вуз. Лицей и оператор не отвечают за
решения вузов и за последствия решений, принятых только на основании
сведений сервиса.
""",
    "uz": """
## 1. Imkoniyatlar bahosi

Qabul qilinish imkoniyati, oliygohga mosligi va prognozlar kiritilgan
maʼlumotlar va ochiq statistika asosida avtomatik hisoblanadi. Ular taxminiy
xususiyatga ega va qabul qilinishni kafolatlamaydi.

## 2. Oliygohlar haqidagi maʼlumotlar

Oliygohlar, muddatlar, narxlar, talablar va imkoniyatlar haqidagi maʼlumotlar
ochiq manbalardan yigʻiladi va eskirgan yoki xato boʻlishi mumkin. Ariza
topshirishdan oldin ularni oliygohning rasmiy saytida tekshiring.

## 3. AI javoblari

Qabul boʻyicha AI-yordamchi maslahatlari avtomatik yaratiladi va notoʻgʻri
boʻlishi mumkin; ular rasmiy maslahat hisoblanmaydi.

## 4. Qarorlar

Qabul toʻgʻrisidagi qarorni faqat oliygoh qabul qiladi. Litsey va operator
oliygohlar qarorlari va faqat xizmat maʼlumotlari asosida qabul qilingan
qarorlar oqibatlari uchun javobgar emas.
""",
    "en": """
## 1. Estimates

Admission chances, university fit and forecasts are calculated automatically
from the data entered and public statistics. They are indicative only and do
not guarantee admission.

## 2. University information

Information about universities, deadlines, costs, requirements and
opportunities is collected from public sources and may be outdated or wrong.
Check it on the university's official website before applying.

## 3. AI answers

The admission AI assistant's suggestions are generated automatically and may
be inaccurate; they are not official advice.

## 4. Decisions

Only the university decides on admission. The lyceum and the operator are not
responsible for universities' decisions or for the consequences of decisions
made solely on the service's information.
""",
}

DRAFTS: dict[tuple[str, str], dict[str, dict[str, str] | str]] = {
    ("privacy", "global"): PRIVACY,
    ("terms", "global"): TERMS,
    ("biometric", "global"): BIOMETRIC,
    ("ai", "global"): AI,
    ("admission_privacy", "admission"): ADMISSION_PRIVACY,
    ("admission_terms", "admission"): ADMISSION_TERMS,
    ("admission_disclaimer", "admission"): ADMISSION_DISCLAIMER,
}
"""The default draft of every series (kind, app scope)."""

LOCALES = ("uz", "ru", "en")


def document(key: tuple[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """The title and the Markdown body of a series, keyed by locale."""
    texts = DRAFTS[key]
    title = texts["title"]
    assert isinstance(title, dict)
    body = {}
    for locale in LOCALES:
        sections = texts[locale]
        assert isinstance(sections, str)
        body[locale] = _body(locale, sections)
    return title, body


INSERT = text(
    "INSERT INTO legal.documents "
    "(id, kind, app_scope, version, status, title, body_markdown, announcement) "
    "SELECT :id, CAST(:kind AS varchar), CAST(:scope AS varchar), 1, 'draft', "
    "CAST(:title AS jsonb), CAST(:body AS jsonb), NULL "
    "WHERE NOT EXISTS (SELECT 1 FROM legal.documents "
    "WHERE kind = :kind AND app_scope = :scope)"
)

DELETE = text(
    "DELETE FROM legal.documents WHERE kind = :kind AND app_scope = :scope "
    "AND status = 'draft' AND version = 1 "
    "AND title = CAST(:title AS jsonb) AND body_markdown = CAST(:body AS jsonb)"
)


def _params(key: tuple[str, str]) -> dict[str, str]:
    title, body = document(key)
    return {
        "kind": key[0],
        "scope": key[1],
        "title": json.dumps(title, ensure_ascii=False),
        "body": json.dumps(body, ensure_ascii=False),
    }


def upgrade() -> None:
    """Insert a draft for every series that has no document at all."""
    bind = op.get_bind()
    for key in DRAFTS:
        bind.execute(INSERT, {"id": uuid7(), **_params(key)})


def downgrade() -> None:
    """Remove the drafts this migration inserted, if nobody edited them."""
    bind = op.get_bind()
    for key in DRAFTS:
        bind.execute(DELETE, _params(key))
