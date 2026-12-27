Waystone 2.5.0 для Windows x64 — сторонние компоненты

Лицензии в этой папке относятся к указанным компонентам. Они не задают
условий распространения собственного кода Waystone или материалов игры.

Path of Exile 2

This product isn't affiliated with or endorsed by Grinding Gear Games in any way.

Права на игру и её материалы принадлежат Grinding Gear Games (GGG) и другим
правообладателям. В архиве нет данных дерева пассивных умений. По вашей
команде Waystone загружает data.json из официального репозитория GGG,
проверяет контрольную сумму и создаёт локальную копию нужных данных.
Используйте их в личных некоммерческих целях с учётом правил GGG.

Исходный файл и условия использования
https://github.com/grindinggear/poe2-skilltree-export/blob/73854d1d3484e99dac5a4f82f3b6e0ab9ee45c18/data.json
https://www.pathofexile.com/developer/docs/data
https://www.pathofexile.com/developer/docs
https://www.pathofexile.com/legal/terms-of-use-and-privacy-policy

Справочник свойств и названий

Таблицы, названия и описания игровых свойств принадлежат Grinding Gear Games.
Исходные таблицы и готовые справочники не включены в переносимый архив.
По запросу игрока Waystone получает закреплённые версии публичных файлов,
проверяет их контрольные суммы и собирает локальный каталог.

Path of Building Community. Файл лицензии PathOfBuilding/LICENSE.txt.
https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/tree/868135ae474ee4014a32e3bd6a4a1d7a6e1ad4e9/src/Data

Сопоставление русских и английских шаблонов использует Exiled Exchange 2.
Waystone оставляет совпадения с каталогом и нормализует числовые диапазоны.
Файл лицензии ExiledExchange2/LICENSE.txt.
https://github.com/Kvan7/Exiled-Exchange-2/tree/ea5ef6ea9db83d4248b4e77a8c8f4f6b91f505b5/renderer/public/data

Категории, сводные свойства и формат ссылки для ручного поиска аналогов
сверены с Exiled Exchange 2 v1.0.101. Лицензия MIT указана выше.
https://github.com/Kvan7/Exiled-Exchange-2/tree/v1.0.101/renderer/src/web/price-check
Подключение к локальному серверу Exchange сверено с клиентом v1.0.101.
https://github.com/Kvan7/Exiled-Exchange-2/blob/v1.0.101/main/src/proxy.ts
https://github.com/Kvan7/Exiled-Exchange-2/blob/v1.0.101/main/src/server.ts
https://github.com/Kvan7/Exiled-Exchange-2/blob/v1.0.101/renderer/src/web/price-check/trade/pathofexile-trade.ts
Ориентиры цен уникальных предметов — poe.ninja, https://poe.ninja/docs/api

Источник рекомендаций для Trinity Cyclone — руководство Ronarray
https://mobalytics.gg/poe-2/builds/cyclone-duelist-build-leveling-starter

Golos Text

Copyright 2019 The Golos Text Project Authors (https://github.com/googlefonts/golos-text)
SIL Open Font License, Version 1.1. Текст лицензии в GolosText/OFL.txt.
https://github.com/google/fonts/tree/main/ofl/golostext

Qt, PySide6 и Shiboken6 версии 6.12.1

Copyright (C) The Qt Company Ltd. and other contributors.

Waystone использует Qt Core, Gui, Widgets, Network, SVG, плагины, переводы,
PySide6-Essentials и Shiboken6 на условиях GNU LGPL версии 3. Тексты лицензий
находятся в Qt/LGPL-3.0-only.txt и Qt/GPL-3.0-only.txt.

Программа загружает библиотеки динамически. Можно менять их, заменять
совместимыми версиями и проводить обратную разработку для отладки этих
изменений. Чтобы проверить замену, закройте Waystone, сделайте копию папки
программы и замените соответствующие DLL или PYD в _internal/PySide6
и _internal/shiboken6 этой копии. Сохраните имена файлов и структуру папок.
Нужны совместимые версии для Windows x64 и Python 3.13.

Исходный код библиотек и переводы можно скачать бесплатно по прямым ссылкам
https://download.qt.io/archive/qt/6.12/6.12.1/submodules/qtbase-everywhere-src-6.12.1.tar.xz
https://download.qt.io/archive/qt/6.12/6.12.1/submodules/qtsvg-everywhere-src-6.12.1.tar.xz
https://download.qt.io/archive/qt/6.12/6.12.1/submodules/qtimageformats-everywhere-src-6.12.1.tar.xz
https://download.qt.io/archive/qt/6.12/6.12.1/submodules/qttranslations-everywhere-src-6.12.1.tar.xz
https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/pyside-setup-everywhere-src-6.12.1.tar.xz

Последний архив включает PySide6 и Shiboken6. Копия той же версии
https://github.com/pyside/pyside-setup/tree/v6.12.1

В Qt/THIRD-PARTY-NOTICES.txt собраны уведомления о компонентах Qt,
включая библиотеки для работы со шрифтами и изображениями.
Исходный список Public Suffix List для Qt Network доступен по лицензии MPL 2.0
https://raw.githubusercontent.com/publicsuffix/list/e452c7058d6946bd76952b128c12f5ce87a5acb8/public_suffix_list.dat

Для программного вывода графики Qt поставляется с opengl32sw.dll.
В нём используются Mesa 11.2.2 и LLVM 3.6.2. См. Qt/Mesa/LICENSE.txt,
Qt/LLVM/LICENSE.TXT и Qt/LLVM/THIRD-PARTY-NOTICES.txt.
https://archive.mesa3d.org/older-versions/11.x/11.2.2/mesa-11.2.2.tar.xz
https://github.com/llvm/llvm-project/tree/llvmorg-3.6.2/llvm

Python, OpenSSL и PyInstaller

CPython 3.13.17 и часть стандартной библиотеки входят в сборку.
В Python/LICENSE.txt и Python/THIRD-PARTY-NOTICES.txt собраны условия
Python Software Foundation и уведомления о зависимостях, включая libffi,
bzip2, zlib, libmpdec и XZ Utils.
https://github.com/python/cpython/tree/v3.13.17

Библиотеки libcrypto-3.dll и libssl-3.dll входят в OpenSSL 3.5.9.
Copyright (c) 1998-2026 The OpenSSL Project Authors
Copyright (c) 1995-1998 Eric A. Young, Tim J. Hudson
Лицензия Apache версии 2.0 приведена в OpenSSL/LICENSE.txt.
https://github.com/openssl/openssl/tree/openssl-3.5.9

В сборке используется загрузчик PyInstaller 6.22.3. Исключение для
загрузчика и условия Apache 2.0 для вспомогательных модулей приведены
в PyInstaller/COPYING.txt.
https://github.com/pyinstaller/pyinstaller/tree/v6.22.3

Компоненты Microsoft Visual C++

© Microsoft Corporation. All rights reserved.

Файлы VCRUNTIME140*.dll и MSVCP140*.dll поставляются вместе с Python
или библиотеками Qt для Windows. Для этих файлов действуют условия Microsoft.
Перед использованием ознакомьтесь с разделом Additional Conditions for this
Windows binary build в Python/LICENSE.txt. Сохраняйте уведомления о правах.
При дальнейшей передаче компонентов Microsoft соблюдайте условия их поставки.
https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files
