import { icon } from './icons.js';
import { mountAssistant } from './assistant.js';
import { formatTypography, keepShortWords } from './typography.js';

const original = 'https://energytool.mts.ru';
const services = [
  ['Поиск коммерческих потерь', '/commercial_losses'],
  ['Облачная платформа учета', '/askue', [['Возможности платформы', '/askue/opportunities'], ['Поддерживаемые виды связи и оборудование', '/askue/equipment'], ['Стоимость внедрения АСКУЭ', '/askue/price'], ['АСКУЭ для СНТ', '/askue/snt'], ['АСКУЭ на предприятии', '/askue/askue-company']]],
  ['Солнечные электростанции', '/solar-panels', [['Солнечные панели в России для дома и бизнеса', '/solar-panels/solar-energy'], ['Солнечные батареи на предприятиях', '/solar-panels/solar-battery'], ['Выгодны ли солнечные панели для производства', '/solar-panels/solar-benefit']]],
  ['Выявление майнинговых ферм', '/mining'],
  ['Цифровой водоканал', '/vodokanal', [['Автоматизированная система контроля водоснабжения', '/vodokanal/vodokanal-article']]],
  ['ИИ-технологии в энергетике', '/metering-devices'],
  ['Термоконтур', '/termokontur'],
  ['ОРЭМ', '/orem', [['Как предприятию начать экономить на оптовом рынке электроэнергии', '/orem/orem-start-saving']]]
];
const solutions = [
  ['/commercial_losses', 'Поиск<br>коммерческих потерь', 'Программная платформа позволит быстро и своевременно выявить участки сети, на которых происходит хищение'],
  ['/askue', 'Облачная<br>платформа учета', 'Упрощает сбор показаний и значительно уменьшает затраты энергосбытовых компаний при учете потребления электроэнергии'],
  ['/mining', 'Выявление<br>майнинговых ферм', 'Своевременное обнаружение подозрительной активности потенциальных майнинговых ферм с указанием их расположения'],
  ['/vodokanal', 'Цифровой<br>водоканал', 'Сбор и анализ информации с приборов учета воды и датчиков давления с оповещением об аварийных ситуациях'],
  ['/solar-panels', 'Солнечные панели<br>под ключ', 'Поставка и монтаж под ключ солнечных электростанций мощностью от 5 кВт до сотен МВт'],
  ['/termokontur', 'Термоконтур', 'Платформа мониторинга устройств, задействованных в отслеживании температуры и иных параметров, установленная на облачных серверах ПАО МТС']
];
const benefits = [
  ['Надежность и безопасность', 'Дата-центры уровня Tier III, наличие необходимых сертификатов, соответствие законодательным требованиям'],
  ['Гибкость и прозрачность', 'Гибкая модель тарификации, прозрачная стоимость услуг, готовая и легко масштабируемая инфраструктура'],
  ['Индивидуальный подход', 'Каждому клиенту предлагаем кастомизацию решений, которые наилучшим образом подходят именно его инфраструктуре'],
  ['Высокие оценки и награды', '«Лучшее IT-решение для энергетики» лауреата премии «Цифровых Вершин»'],
  ['Современные технологии', 'Экспертиза в сфере ИТ и опыт в анализе больших данных, накопленные в телекоммуникационном бизнесе'],
  ['Уникальное решение', 'Код написан силами МТС. Используется ПО с открытым кодом, одобренное в РФ']
];
const faq = [
  ['Работаете ли вы с персональными данными?', 'Мы не работаем с персональными данными, для программных решений используются исключительно данные заказчика.'],
  ['Доступен ли пробный период?', 'Доступен. Условия пробных периодов предоставляются индивидуально.'],
  ['Смогу ли я в дальнейшем изменить условия контракта?', 'Да! Все программные решения ENERGYTOOL являются масштабируемыми и легко кастомизируются.'],
  ['Где мне взять установочный файл с программой?', 'У нас SaaS-решение, ПО распространяется в виде интернет-сервиса, специальные действия по установке ПО на стороне пользователя не требуются.'],
  ['Сколько стоит ваше решение?', 'Стоимость рассчитывается индивидуально. Заявки направляйте по форме выше.'],
  ['Инструкция пользователя', 'Инструкция входа в личный кабинет (PDF, 2,2 МБ)', '/static/media/instruction_lk.7e3a37e53d2f08774107.pdf'],
  ['Функциональные характеристики программного обеспечения', 'Функциональные характеристики программного обеспечения (PDF, 459 КБ)', '/static/media/func_charact_software.fb5b0e19607d22a81912.pdf']
];
const legal = [
  ['Согласие на обработку персональных данных', '/user-agreement'],
  ['Политика обработки персональных данных', 'https://moskva.mts.ru/about/investoram-i-akcioneram/korporativnoe-upravlenie/dokumenti-pao-mts/politika-obrabotka-personalnih-dannih-v-pao-mts'],
  ['Оферта на поставку оборудования', '/offer-equipment'],
  ['Оферта на лицензии EnergyTool', '/offer-license'],
  ['Оферта на настройку и монтаж оборудования', '/offer-installation'],
  ['Условия акции', '/condition-promotion']
];
const ext = (text, url) => '<a href="' + (url.startsWith('/') ? original + url : url) + '" target="_blank" rel="noopener">' + text + '<span aria-hidden="true" class="external-mark">↗</span><span class="sr-only"> — внешний сайт</span></a>';
const anchors = '<a href="#solutions">Все решения</a><a href="#geography">География проектов</a><a href="#faq">Вопросы и ответы</a>';
const serviceRow = ([title, url, children]) => '<div class="service-row">' + ext(title, url) + (children ? '<details class="service-children"><summary aria-label="Подразделы: ' + title + '">' + icon('chevron', 18) + '</summary><div>' + children.map(([n,p]) => ext(n,p)).join('') + '</div></details>' : '') + '</div>';

document.querySelector('#solutions-grid').innerHTML = solutions.map(([path, title, description]) =>
  '<a class="solution-card" href="' + original + path + '" target="_blank" rel="noopener" style="--card-image:url(/assets/' + path.slice(1) + '.jpg)">' +
  '<h3>' + title + '</h3><p>' + description + '</p><span class="solution-arrow" aria-hidden="true">↗</span><span class="sr-only"> — внешний сайт</span></a>'
).join('');
document.querySelector('#benefit-grid').innerHTML = benefits.map(([title, copy], i) =>
  '<article class="benefit"><img src="/assets/advantage-' + (i + 1) + '.svg" alt="" width="56" height="56" loading="lazy"><h3>' + title + '</h3><p>' + copy + '</p></article>'
).join('');
document.querySelector('#faq-list').innerHTML = faq.map(([question, answer, url]) =>
  '<details class="faq-item" name="faq"><summary><span>' + question + '</span><span class="faq-plus" aria-hidden="true"></span></summary><div class="faq-answer">' + (url ? ext(answer, url) : '<p>' + answer + '</p>') + '</div></details>'
).join('');
document.querySelector('#footer-links').innerHTML = [...services, ...legal].map(([title, path]) =>
  '<li>' + ext(title, path) + '</li>'
).join('');

const servicesMenu = document.querySelector('#services-menu');
const mobileMenu = document.querySelector('#mobile-nav');
servicesMenu.innerHTML = '<p>Услуги</p>' + services.map(serviceRow).join('') + '<div class="menu-anchors">' + anchors + '</div>';
mobileMenu.innerHTML = '<a class="mobile-home" href="/">Главная страница</a>' + services.map(serviceRow).join('') + ext('Магазин','/shop') + '<div class="menu-anchors">' + anchors + '</div>' + legal.map(([title, path]) => ext(title, path)).join('') + '<button class="button button-red" type="button" data-notice="login">Войти</button>';

const servicesToggle = document.querySelector('#services-toggle');
const mobileToggle = document.querySelector('#mobile-toggle');
const launcher = document.querySelector('#open-assistant');
const menuMedia = matchMedia('(max-width: 960px)');
function toggleServices(open) {
  servicesMenu.hidden = !open;
  servicesToggle.setAttribute('aria-expanded', String(open));
}
function toggleMobile(open) {
  mobileMenu.hidden = !open;
  mobileToggle.setAttribute('aria-expanded', String(open));
  mobileToggle.setAttribute('aria-label', open ? 'Закрыть меню' : 'Открыть меню');
  mobileToggle.querySelector('[data-icon]').innerHTML = icon(open ? 'close' : 'menu', 26);
}
document.querySelectorAll('[data-icon]').forEach(el => { el.innerHTML = icon(el.dataset.icon, el.dataset.icon === 'menu' ? 26 : 20); });
servicesToggle.addEventListener('click', () => toggleServices(servicesMenu.hidden));
mobileToggle.addEventListener('click', () => toggleMobile(mobileMenu.hidden));
menuMedia.addEventListener('change', () => {
  toggleServices(false);
  toggleMobile(false);
});
document.addEventListener('click', e => {
  if (!e.target.closest('.service-nav')) toggleServices(false);
  if (e.target.closest('#services-menu a')) toggleServices(false);
  if (e.target.closest('#mobile-nav a') || (!mobileMenu.hidden && !e.composedPath().includes(mobileMenu.parentElement))) toggleMobile(false);
});
document.addEventListener('keydown', e => {
  if (e.defaultPrevented || e.key !== 'Escape') return;
  if (!mobileMenu.hidden) { toggleMobile(false); mobileToggle.focus(); }
  else if (!servicesMenu.hidden) { toggleServices(false); servicesToggle.focus(); }
});

const chat = mountAssistant(document.querySelector('#assistant'), launcher);
formatTypography(document.body);
launcher.addEventListener('click', () => {
  toggleServices(false);
  toggleMobile(false);
  chat.open();
});

const notice = document.querySelector('#site-notice');
const noticeChat = document.querySelector('#notice-chat');
document.addEventListener('click', e => {
  const kind = e.target.closest('[data-notice]')?.dataset.notice;
  if (!kind) return;
  toggleMobile(false);
  const login = kind === 'login';
  notice.querySelector('h2').textContent = login ? 'Вход в личный кабинет' : 'Заказать консультацию';
  notice.querySelector('p').textContent = keepShortWords(login
    ? 'Вход доступен на оригинальном сайте EnergyTool.'
    : 'В демоверсии можно пройти консультацию в чате и оформить тестовую заявку.');
  noticeChat.hidden = login;
  notice.showModal();
});
notice.querySelector('.notice-close').addEventListener('click', () => notice.close());
noticeChat.addEventListener('click', () => { notice.close(); chat.open(); });
if (new URL(location.href).searchParams.get('assistant') === '1') chat.open();
