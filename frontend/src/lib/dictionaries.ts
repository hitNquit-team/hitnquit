/** Names of the exit reason codes of app/domain/exit_reasons.py. */
export const REASONS: Record<string, string> = {
  compensation: "Оплата праці",
  career_growth: "Немає кар'єрного росту",
  management: "Стосунки з керівництвом",
  work_environment: "Атмосфера в колективі",
  work_life_balance: "Перевантаження",
  job_fit: "Робота не підійшла",
  relocation: "Переїзд",
  career_change: "Зміна професії",
  personal: "Особисті обставини",
  retirement: "Вихід на пенсію",
  end_of_contract: "Завершення контракту",
  redundancy: "Скорочення",
  dismissal_performance: "Звільнення через результати",
  dismissal_conduct: "Звільнення через порушення",
  other: "Інше",
};

/** What could have kept the person: the Retention codes of scripts/demo_exits.py. */
export const RETENTION: Record<string, string> = {
  pay: "Вища оплата",
  growth: "Можливість росту",
  flexibility: "Гнучкий графік",
  workload: "Менше навантаження",
  manager: "Інший керівник",
  team: "Інша команда",
  nothing: "Ніщо",
};

export const EDUCATION: Record<string, string> = {
  secondary: "Середня освіта",
  vocational: "Професійна освіта",
  bachelor: "Бакалавр",
  master: "Магістр",
  doctorate: "Докторський ступінь",
  other: "Освіта",
};

export const reasonName = (code: string): string => REASONS[code] ?? code;

/** What went wrong and what to do, by error code. */
export const ERRORS: Record<string, [string, string]> = {
  UNREADABLE_DOCUMENT: ["У файлі немає тексту", "Схоже, це скан, порожній або пошкоджений файл. Виберіть PDF або DOCX, у якому текст можна виділити."],
  PARSING_FAILED: ["Цей документ не схожий на резюме", "Система не знайшла в ньому досвіду чи навичок. Резюме має бути англійською."],
  UNSUPPORTED_MEDIA_TYPE: ["Такий формат не підтримується", "Виберіть файл PDF або DOCX."],
  PAYLOAD_TOO_LARGE: ["Файл завеликий", "Виберіть файл до 5 МБ."],
  VALIDATION_ERROR: ["Файл не прийнято", "Він порожній або не вибраний. Виберіть PDF або DOCX."],
  API_UNAVAILABLE: ["Немає зв'язку з сервером", "Перевірте, що стек запущено (docker compose ps) і працює python -m scripts.demo_ui."],
  EXIT_NOT_POSSIBLE: ["Це звільнення вже записано", "Список оновлено. Виберіть іншого працівника."],
  TIMEOUT: ["Обробка триває надто довго", "Перевірте, що worker працює: docker compose logs worker."],
};

export const errorText = (code: string): [string, string] =>
  ERRORS[code] ?? ["Не вдалося виконати дію", `Код помилки: ${code}. Подробиці є в логах: docker compose logs web worker.`];
