# Примеры запросов для демонстрации агента

## Примеры параметров для каждого инструмента MCP

### 1. `health`
**Параметры:** нет

**Пример запроса к MCP:**
```json
{
  "method": "tools/call",
  "params": {
    "name": "health",
    "arguments": {}
  }
}
```

---

### 2. `analyze_repository_health`
**Параметры:**
- `repo` (string, обязательный): `"microsoft/vscode"` или `"gitlab-org/gitlab/278964"`
- `platform` (string, обязательный): `"github"` или `"gitlab"`
- `period_days` (integer, опциональный): `30` (по умолчанию), максимум 365

**Примеры запросов к агенту:**
- "Проанализируй здоровье репозитория microsoft/vscode на GitHub за последние 30 дней"
- "Оцени состояние проекта facebook/react на GitHub за последние 60 дней"
- "Как дела у репозитория gitlab-org/gitlab на GitLab?"

---

### 3. `compare_repositories`
**Параметры:**
- `repos` (list, обязательный): `[{"platform": "github", "repo": "microsoft/vscode"}, {"platform": "github", "repo": "facebook/react"}]`
- `metrics` (list, опциональный): `["commits", "contributors", "open_issues"]` или не указывать (сравнение всех метрик)

**Примеры запросов к агенту:**
- "Сравни репозитории microsoft/vscode и facebook/react на GitHub"
- "Сравни активность между kubernetes/kubernetes и docker/docker на GitHub"
- "Какая разница между нашими проектами на GitHub и GitLab?"

---

### 4. `analyze_team_activity`
**Параметры:**
- `team_name` (string, обязательный): `"Backend Team"` или `"Frontend Team"`
- `repos` (list, обязательный): `[{"platform": "github", "repo": "owner/repo1"}, {"platform": "gitlab", "repo": "owner/repo2"}]`
- `period_days` (integer, опциональный): `30` (по умолчанию), максимум 365

**Примеры запросов к агенту:**
- "Проанализируй активность команды Backend Team по репозиториям microsoft/vscode и facebook/react на GitHub за последний месяц"
- "Какая активность у команды Frontend Team за последние 60 дней?"

---

### 5. `detect_technical_debt`
**Параметры:**
- `repos` (list, обязательный): `[{"platform": "github", "repo": "owner/repo"}]`
- `threshold_days` (integer, опциональный): `30` (по умолчанию), максимум 365

**Примеры запросов к агенту:**
- "Выяви техдолг в репозиториях microsoft/vscode и facebook/react на GitHub"
- "Найди старые issues и PR старше 60 дней в проекте kubernetes/kubernetes на GitHub"

---

### 6. `predict_project_health`
**Параметры:**
- `repo` (string, обязательный): `"microsoft/vscode"`
- `platform` (string, обязательный): `"github"` или `"gitlab"`
- `forecast_days` (integer, опциональный): `7`, `14` или `30` (по умолчанию 30)

**Примеры запросов к агенту:**
- "Спрогнозируй здоровье проекта microsoft/vscode на GitHub на следующие 30 дней"
- "Как будет выглядеть проект facebook/react через 2 недели?"
- "Предскажи состояние репозитория kubernetes/kubernetes на GitHub на неделю вперед"

---

### 7. `predict_delivery_risk`
**Параметры:**
- `repo` (string, обязательный): `"microsoft/vscode"`
- `platform` (string, обязательный): `"github"` или `"gitlab"`
- `deadline` (string, обязательный): `"2024-12-31"` (формат ISO 8601)
- `target_commits` (integer, опциональный): `100`

**Примеры запросов к агенту:**
- "Оцени риск срыва дедлайна для проекта microsoft/vscode на GitHub. Дедлайн 31 декабря 2024 года, нужно сделать 200 коммитов"
- "Сможем ли мы успеть к релизу 15 января 2025 года в проекте facebook/react на GitHub?"

---

### 8. `calculate_team_velocity`
**Параметры:**
- `team_name` (string, обязательный): `"Backend Team"`
- `repos` (list, обязательный): `[{"platform": "github", "repo": "owner/repo"}]`
- `period_days` (integer, опциональный): `30` (по умолчанию)

**Примеры запросов к агенту:**
- "Рассчитай скорость команды Backend Team по репозиториям microsoft/vscode и facebook/react на GitHub за последние 30 дней"
- "Какая velocity у команды Frontend Team?"

---

### 9. `detect_code_quality_issues`
**Параметры:**
- `repo` (string, обязательный): `"microsoft/vscode"`
- `platform` (string, обязательный): `"github"` или `"gitlab"`
- `period_days` (integer, опциональный): `30` (по умолчанию)

**Примеры запросов к агенту:**
- "Выяви проблемы качества кода в репозитории microsoft/vscode на GitHub за последние 30 дней"
- "Найди проблемы с PR в проекте kubernetes/kubernetes на GitHub"

---

### 10. `generate_visualization`
**Параметры:**
- `data` (dict, обязательный): `{"commits_by_day": {"Monday": 10, "Tuesday": 15, "Wednesday": 12}}`
- `visualization_type` (string, опциональный): `"table"`, `"chart"` или `"both"` (по умолчанию `"table"`)
- `title` (string, опциональный): `"Активность команды"` (по умолчанию `"Визуализация данных"`)

**Примеры запросов к агенту:**
- "Визуализируй данные о коммитах по дням недели"
- "Создай график активности команды за последний месяц"

---

### 11. `analyze_code_review_bottlenecks`
**Параметры:**
- `repo` (string, обязательный): `"microsoft/vscode"`
- `platform` (string, обязательный): `"github"` или `"gitlab"`
- `period_days` (integer, опциональный): `30` (по умолчанию)

**Примеры запросов к агенту:**
- "Проанализируй узкие места в процессе code review для репозитория microsoft/vscode на GitHub"
- "Почему PR висят по 2 недели в проекте facebook/react на GitHub?"
- "Найди проблемы с ревью кода в kubernetes/kubernetes на GitHub за последние 60 дней"

---

### 12. `analyze_ci_cd_health`
**Параметры:**
- `repo` (string, обязательный): `"microsoft/vscode"`
- `platform` (string, обязательный): `"github"` или `"gitlab"`
- `period_days` (integer, опциональный): `30` (по умолчанию)

**Примеры запросов к агенту:**
- "Проанализируй здоровье CI/CD пайплайнов для репозитория microsoft/vscode на GitHub"
- "Почему CI падает каждый день в проекте facebook/react на GitHub?"
- "Оцени состояние CI/CD в kubernetes/kubernetes на GitHub за последние 30 дней"

---

### 13. `optimize_branch_strategy`
**Параметры:**
- `repo` (string, обязательный): `"microsoft/vscode"`
- `platform` (string, обязательный): `"github"` или `"gitlab"`
- `threshold_days` (integer, опциональный): `30` (по умолчанию)

**Примеры запросов к агенту:**
- "Оптимизируй стратегию управления ветками для репозитория microsoft/vscode на GitHub"
- "Найди мертвые ветки в проекте facebook/react на GitHub, которые не обновлялись больше 60 дней"
- "Проанализируй проблемы с ветками в kubernetes/kubernetes на GitHub"

---

### 14. `assess_release_readiness`
**Параметры:**
- `repo` (string, обязательный): `"microsoft/vscode"`
- `platform` (string, обязательный): `"github"` или `"gitlab"`

**Примеры запросов к агенту:**
- "Оцени готовность проекта microsoft/vscode на GitHub к релизу"
- "Готов ли проект facebook/react на GitHub к релизу завтра?"
- "Можем ли мы выпустить релиз kubernetes/kubernetes на GitHub прямо сейчас?"

---

## 🎯 5 демонстрационных запросов к агенту

### Запрос 1: Базовый анализ здоровья репозитория
**Запрос:**
```
Проанализируй здоровье репозитория microsoft/vscode на GitHub за последние 30 дней
```

**Что демонстрирует:**
- Базовый анализ репозитория
- Оценка метрик (коммиты, контрибьюторы, issues, PR)
- Генерация рекомендаций

---

### Запрос 2: Анализ узких мест в code review
**Запрос:**
```
Почему PR висят по 2 недели в проекте facebook/react на GitHub? Проанализируй узкие места в процессе code review
```

**Что демонстрирует:**
- Выявление проблем в процессе code review
- Анализ времени до первого ревью
- Рекомендации по оптимизации процесса

---

### Запрос 3: Оценка готовности к релизу
**Запрос:**
```
Готов ли проект kubernetes/kubernetes на GitHub к релизу? Оцени готовность к релизу и найди все блокеры
```

**Что демонстрирует:**
- Комплексная оценка готовности к релизу
- Выявление блокеров и критичных issues
- Проверка статуса CI/CD
- Рекомендации по устранению проблем

---

### Запрос 4: Сравнение репозиториев и прогнозирование
**Запрос:**
```
Сравни репозитории microsoft/vscode и facebook/react на GitHub, а затем спрогнозируй здоровье проекта microsoft/vscode на следующие 30 дней
```

**Что демонстрирует:**
- Сравнительный анализ нескольких репозиториев
- Прогнозирование здоровья проекта
- Выявление трендов и потенциальных проблем

---

### Запрос 5: Комплексный анализ CI/CD и оптимизация веток
**Запрос:**
```
Проанализируй здоровье CI/CD пайплайнов для репозитория microsoft/vscode на GitHub за последние 30 дней, а также оптимизируй стратегию управления ветками
```

**Что демонстрирует:**
- Анализ CI/CD здоровья (процент успешных сборок, время выполнения)
- Оптимизация стратегии веток (мертвые ветки, конфликты)
- Комплексные рекомендации по улучшению процесса разработки

---

## 💡 Дополнительные сценарии для демонстрации

### Сценарий 1: Выявление техдолга
```
Выяви техдолг в репозиториях microsoft/vscode и facebook/react на GitHub. Найди все issues и PR старше 60 дней
```

### Сценарий 2: Оценка риска срыва дедлайна
```
Оцени риск срыва дедлайна для проекта kubernetes/kubernetes на GitHub. Дедлайн 31 декабря 2024 года, нужно сделать 500 коммитов
```

### Сценарий 3: Анализ активности команды
```
Проанализируй активность команды Backend Team по репозиториям microsoft/vscode и facebook/react на GitHub за последние 60 дней
```

### Сценарий 4: Проблемы качества кода
```
Выяви проблемы качества кода в репозитории microsoft/vscode на GitHub за последние 30 дней. Найди большие PR, отсутствие описаний и недостаточный review
```

---

## 📝 Примечания

1. **Для публичных репозиториев GitHub** (microsoft/vscode, facebook/react, kubernetes/kubernetes) не требуется API токен, но лимиты запросов ограничены (60 запросов/час без токена).

2. **Для увеличения лимитов** рекомендуется установить `GITHUB_API_TOKEN` в переменных окружения MCP сервера.

3. **Для GitLab репозиториев** требуется `GITLAB_API_TOKEN` для доступа к большинству данных.

4. **Формат репозиториев:**
   - GitHub: `owner/repo` (например, `microsoft/vscode`)
   - GitLab: `owner/repo/project_id` (например, `gitlab-org/gitlab/278964`)

5. **Периоды анализа:**
   - Минимум: 1 день
   - Максимум: 365 дней
   - По умолчанию: 30 дней

