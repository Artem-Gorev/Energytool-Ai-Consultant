from __future__ import annotations

import re
from collections import defaultdict


SOLAR = "23-solar.md"
METERING = "22-askue.md"
PHOTO = "25-meter-reading.md"
LOSSES = "24-losses.md"
WHOLESALE = "21-orem.md"
ASSESSMENT = "03-calculation-and-requests.md"
LIMITS = "02-product-scope-and-limits.md"
NUMBERS = "01-numbers-and-indicators.md"

TOPIC_LABELS = {
    WHOLESALE: "Выход на оптовый рынок",
    METERING: "Облачная платформа учёта",
    SOLAR: "Солнечные электростанции",
    LOSSES: "Поиск коммерческих потерь",
    PHOTO: "Распознавание показаний по фотографии",
}
NUMBER_LABELS = {
    WHOLESALE: "Выход на оптовый рынок",
    METERING: "Платформа учёта",
    SOLAR: "Солнечные станции",
    PHOTO: "Распознавание показаний",
}

# Each cue selects supporting sections from the supplied corpus.
# No answers or product facts are stored in these rules.
SOLAR_SECTIONS = (
    (r"крыш|кровл|фасад|скат|ориентаци|вертикальн|на земле|площад[ьи]", ("Размещение",)),
    (r"шифер|стар\w+\s+(?:крыш|кровл)|демонтаж", ("Не подходит, если", "Оборудование и гарантии")),
    (r"поэтап|наращ|расшир|увелич\w+.{0,18}мощност|\b\d+\s*квт\b", ("Целевой диапазон мощности",)),
    (r"вечер|дневн\w+\s+(?:нагруз|потреблен)|ноч|аккумулятор|накопител|гибрид|резерв|отключ|автоном", ("Два типа станций", "Лучший профиль клиента")),
    (r"окуп|экономи|выработк|эффект", ("Как считается эффект",)),
    (r"рассрочк|лизинг|без вложен|без капитал", ("Механизмы оплаты",)),
    (r"гаранти|деградац|град|служб", ("Оборудование и гарантии",)),
    (r"срок\w*.{0,20}(?:строительств|монтажа|реализац)|когда.{0,15}запуст", ("Сроки реализации",)),
    (r"излиш|прода\w+.{0,20}в сеть", ("Продажа излишков в сеть",)),
)
METERING_SECTIONS = (
    (r"\bsim\b|сим[- ]?(?:карт|к\w+)|оператор\w*\s+связ", ("Приборы каких производителей поддерживаются", "Совместимость и инфраструктура")),
    (r"по цех|арендатор|магазин|несколько.{0,20}(?:объект|точек|площадок)|кабинет", ("Что видно в личном кабинете", "Кому подходит")),
    (r"сво\w+.{0,18}(?:прибор|сч[её]тчик)|совместим|подключен|монтаж", ("Совместимость и инфраструктура",)),
    (r"лайт|профи|конфигураци", ("Две конфигурации",)),
)
WHOLESALE_SECTIONS = (
    (r"аудит|провер\w+.{0,25}уч[её]т|существующ\w+.{0,18}уч[её]т|модерниз", ("Что делает МТС", "Нужно ли менять существующую систему учёта")),
    (r"напрямую|порог|посредник|мвт|квт|допуск|подход", ("Порог доступа определяется присоединённой мощностью", "Три способа организовать учёт")),
    (r"что такое|что значит|расшифр", ("Что это",)),
)
PHOTO_SECTIONS = (
    (r"(?:двух|много)тариф|по тарифам|тарифн\w+\s+зон|год (?:выпуска|производства|изготовления)|серийн\w+\s+номер|штрих[- ]?код|что.{0,25}распозна", ("Что распознаётся",)),
    (r"начисл|коммерческ\w+\s+уч[её]т|расч[её]т\w+\s+с\s+абонент|юридическ\w+\s+значим", ("Важное ограничение по применению",)),
    (r"точност|ошиб|верифиц|верификаци", ("Точность",)),
    (r"\b(?:газ|тепло|вод[ауые])\b|ресурс", ("Поддерживаемые ресурсы",)),
)
LOSS_SECTIONS = (
    (r"доказ|вору|хищен|факт\w*\s+краж|выезжа", ("Что мы не делаем", "Какой результат даёт продукт")),
    (r"разверн|сервер|инфраструктур", ("Можно ли развернуть решение на наших серверах",)),
)
PRODUCT_SECTIONS = {
    SOLAR: SOLAR_SECTIONS,
    METERING: METERING_SECTIONS,
    WHOLESALE: WHOLESALE_SECTIONS,
    PHOTO: PHOTO_SECTIONS,
    LOSSES: LOSS_SECTIONS,
}
ASSESSMENT_LABELS = {
    WHOLESALE: "Для анализа затрат и выхода на оптовый рынок",
    METERING: "Для платформы учёта",
    SOLAR: "Для солнечной станции",
    LOSSES: "Для поиска коммерческих потерь",
    PHOTO: "Для распознавания показаний",
}
ASSESS = re.compile(r"оценк|что.{0,35}(?:нужн|понадоб|предостав)|с чего.{0,20}нача|\bкакие\s+(?:данн|сведени)", re.I)
BILL = re.compile(r"(?:сч[её]т|плат[её]ж|сумм\w*).{0,28}(?:вырос|раст[её]т|увелич|дороже)|провери\w*.{0,25}в сч[её]те|оплачива\w*.{0,25}мощност", re.I)
CATEGORY = re.compile(r"(?:ценов\w+\s+категор|четв[её]рт\w*|[1-6][- ]?(?:я|ая)\s+категор)", re.I)
NUMERIC = re.compile(r"\d|окуп|экономи|эффект|стоим|цен[аыуе]\b|сколько|срок|порог|процент|точност|гаранти", re.I)
SECTION_BUDGET = 4_500
RULES_BUDGET = 6_800


class SectionSelector:
    def __init__(self, chunks: list[dict]):
        self.sections = defaultdict(list)
        self.legacy_rules = []
        for chunk in chunks:
            source = chunk["source"].rsplit("/", 1)[-1]
            name = chunk["heading"].rsplit(" / ", 1)[-1]
            self.sections[source, name].append(chunk)
            if re.match(r"^\d*[-_ ]*(?:rules|правила)(?:\.\w+)?$", source, re.I):
                self.legacy_rules.append(chunk)

    def required(self, question: str, context: str, topics: tuple[str, ...]) -> list[dict]:
        keys = []
        for topic in topics:
            for pattern, names in PRODUCT_SECTIONS.get(topic, ()):
                if re.search(pattern, question, re.I):
                    keys.extend((topic, name) for name in names)
        if ASSESS.search(question):
            keys.extend((ASSESSMENT, ASSESSMENT_LABELS[topic]) for topic in topics if topic in ASSESSMENT_LABELS)
        if LOSSES in topics and re.search(r"архив|суточн|почасов|хватит.{0,20}данн|данн.{0,20}хватит", question, re.I):
            keys.insert(0, (ASSESSMENT, ASSESSMENT_LABELS[LOSSES]))
        if re.search(r"невыгод|не\s+окуп|экономически\s+нецелесообраз", question, re.I):
            keys.append((ASSESSMENT, "Бесплатная предварительная оценка"))
        if BILL.search(question):
            keys.extend((("14-tariffs.md", "Что именно растёт"), ("10-market.md", "Из чего состоит счёт за электроэнергию")))
        if CATEGORY.search(question) or (BILL.search(question) and CATEGORY.search(context)):
            keys.append(("11-price-categories.md", "Шесть категорий"))
        if WHOLESALE in topics and re.match(r"^(?:а\s+)?что такое", question, re.I):
            keys.append(("10-market.md", "Розница и опт"))
        if PHOTO in topics and METERING in topics and ASSESS.search(question):
            keys.extend(((PHOTO, "Какую задачу закрывает"), (METERING, "Совместимость и инфраструктура")))
        if re.search(r"реактив\w+\s+энерги", question, re.I):
            keys.append(("17-faq.md", "Что такое реактивная энергия и почему за неё берут деньги"))
        return self.get_sections(keys, SECTION_BUDGET)

    def rules(self, question: str, topics: tuple[str, ...], documents: list[dict]) -> list[dict]:
        keys = [(LIMITS, "Общие границы")]
        if not topics:
            # Require repeated signals before attaching a product-specific rule.
            sources = [doc["source"].rsplit("/", 1)[-1] for doc in documents[:5]]
            topics = tuple(topic for topic in TOPIC_LABELS if sources.count(topic) >= 2)
        keys.extend((LIMITS, TOPIC_LABELS[topic]) for topic in topics)
        if NUMERIC.search(question):
            matched = [topic for topic in topics if topic in NUMBER_LABELS]
            # Preserve each topic's limitations rather than letting a long
            # numerical table crowd out the other topic's conditions.
            number_sections = [(NUMBERS, NUMBER_LABELS[topic]) for topic in matched]
            if WHOLESALE in topics or re.search(r"порог|присоедин[её]нн|напряжени", question, re.I):
                number_sections.append((NUMBERS, "Пороги, связанные с учётом"))
            if len(matched) <= 1:
                keys.extend(number_sections)
        return [*self.legacy_rules, *self.get_sections(keys, RULES_BUDGET)]

    def get_sections(self, keys: list[tuple[str, str]], budget: int) -> list[dict]:
        documents = []
        for key in dict.fromkeys(keys):
            section = self.sections.get(key, ())
            size = sum(len(chunk["text"]) + len(chunk["heading"]) + 25 for chunk in section)
            if size <= budget:
                documents.extend(section)
                budget -= size
        return documents
