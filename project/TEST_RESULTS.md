# Результаты тестирования

## Окружение

- macOS (ARM64)
- Python 3
- Java 23.0.1
- Z3 5.5.0
- Официальный `funny-runtime.jar` из репозитория курса

## Автоматические тесты

Команда:

```bash
python3 -m unittest discover -s tests -v
```

| Набор тестов | Пройдено |
|---|---:|
| Frontend | 17/17 |
| Backend | 17/17 |
| Integration | 10/10 |
| Всего | 44/44 |

Результат:

```text
Ran 44 tests in 39.467s

OK
```

Все тесты успешно пройдены, в том числе положительные и отрицательные тесты, проверки типов, оптимизаций, массивов, рекурсии, множественного возврата и исключений JVM.

## Проверка компиляции и запуска

- Генерация IR с оптимизациями и без них — успешно.
- Построение CFG — успешно.
- Генерация `build/Main.class` и просмотр байт-кода через `javap -c -s` — успешно.

| Команда | Полученный результат |
|---|---|
| `python3 compiler.py examples/sum.funny --run sum --arg 5` | `10` |
| `python3 compiler.py examples/arrays.funny --run growarray` | `[42, 0, 0, 17]` |

## Бонус 1. Runtime assert/assume

| Команда | Полученный результат |
|---|---|
| `python3 compiler.py examples/asserts.funny --run check --arg 0` | `0` |
| `python3 compiler.py examples/asserts.funny --run check --arg 0 --runtime-asserts` | `java.lang.AssertionError` (ожидаемое исключение) |

## Бонус 2. Проверка оптимизаций через Z3

Команда:

```bash
python3 validate.py
```

Результат:

```text
add_zero: unsat
mul_one: unsat
bad_add: sat
(
  (define-fun x () (_ BitVec 32)
    #x00000000)
)
```

Преобразования `x + 0 → x` и `x * 1 → x` эквивалентны для 32-битных целых чисел. Для намеренно неправильного преобразования `x + 1 → x` найден контрпример `x = 0`.

## Вывод

Все 44 автоматических теста успешно пройдены. Компиляция и запуск программ на JVM с официальным рантаймом проверены. Проверки обоих бонусных заданий дали ожидаемые результаты.
