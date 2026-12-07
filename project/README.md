# Funny — T0

## Подготовка

В корне репозитория разместить папку `project` и выполнить:

```bash
cd project
python3 prepare.py
```

Скрипт копирует `lexer.py`, `parser.py`, `typechecker.py` из HW01–HW03. Старые домашние работы не меняются. Полученные файлы нужно сохранить в `project` вместе с остальными файлами проекта.

## Запуск

```bash
python3 compiler.py examples/arrays.funny --stage tokens
python3 compiler.py examples/arrays.funny --stage ast
python3 compiler.py examples/arrays.funny --stage desugar
python3 compiler.py examples/arrays.funny --stage types
```

Без `--stage` выводится AST после обессахаривания и проверки типов.

## Тесты

```bash
python3 -m unittest discover -s tests -v
```

Пример ошибки:

```bash
python3 compiler.py examples/error.funny
```
