"""Синтетические карточки флаконов. Формат Ctrl+C также проверен по
https://github.com/Kvan7/Exiled-Exchange-2/issues/46 и https://poe2db.tw/ru/Flasks.
"""

import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_gear import gear as make_item

import gear
import swap


def flask(
    amount=710, seconds: float | None = 5, capacity: int | None = 75, cost=10, mods="", mana=False, **flags
):
    kind, resource = ("Mana Flasks", "Mana") if mana else ("Life Flasks", "Life")
    time = f" over {seconds} Seconds" if seconds is not None else ""
    charges = f"Consumes {cost} of {capacity} Charges on use" if capacity is not None else ""
    return make_item(kind, mods, props=f"Recovers {amount} {resource}{time}\n{charges}", **flags)


def legacy(mana=False):
    item = flask(271, 2.5, mana=True) if mana else flask()
    item["name"] = (
        "Aged Giant Mana Flask of the Constant" if mana else "Prudent Colossal Life Flask of the Continuous"
    )
    item["partial"] = True
    item["unknown_count"] = 2
    item.pop("flask_bonuses")
    item.pop("unknown_lines")
    return item


def review(new, old, slot="Flask1", level=70):
    return swap.review(new, {slot: old} if old else {}, slot, level, "cyclone", ["life"], {}, False, [])


def row(result, prefix):
    return next(r[1:] for r in result["rows"] if r[0].startswith(prefix))


class Cards(unittest.TestCase):
    def test_en_header_modifiers_and_instruction_do_not_double_count(self):
        item = make_item(
            "Life Flasks",
            """59% increased Amount Recovered
36% increased Charges
--------
Right click to drink. Can only hold charges while in belt. Refill at Wells or by killing monsters.""",
            props="""Recovers 1129 (augmented) Life over 5 Seconds
Consumes 10 of 102 (augmented) Charges on use
Currently has 11 Charges""",
        )
        self.assertEqual(item["stats"], {"recovery": 1129, "seconds": 5, "uses": 10})
        self.assertFalse(item["partial"])
        self.assertEqual(row(review(item, flask()), "В среднем"), ["142", "225,8", "+83,8"])

    def test_ru_mana_header_and_separate_charge_effects(self):
        item = gear.parse_item("""Класс предмета: Флаконы маны
Редкость: Волшебный
Проверочный флакон маны
--------
Восстанавливает 285 (augmented) маны за 3,50 сек.
Расходует 10 из 75 зарядов при использовании
Содержит зарядов: 13
--------
Требуется: Уровень 40
--------
Уровень предмета: 64
--------
50% увеличение объёма восстановления
30% увеличение количества получаемых зарядов
Получает зарядов в секунду: 0,2""")
        self.assertEqual(item["stats"], {"recovery": 285, "seconds": 3.5, "uses": 7})
        self.assertFalse(item["partial"])
        result = review(item, flask(285, 3.5, mana=True), "Flask2")
        self.assertEqual(row(result, "Бонус"), ["0%", "30%", "+30 п.п."])
        self.assertEqual(row(result, "Зарядов"), ["0", "0,2", "+0,2"])
        self.assertEqual(result["tone"], "good")

    def test_unsupported_condition_is_never_applied_to_base_value(self):
        for line in (
            "55% more Recovery if used while on Low Life",
            "На 55% больше восстановления, если используется при малом количестве здоровья",
        ):
            item = flask(mods=line)
            self.assertEqual(item["unknown_lines"], [line])
            result = review(item, flask())
            self.assertTrue(result["incomplete"])
            self.assertEqual(row(result, "За глоток"), ["710", "710", "0"])
            self.assertEqual(result["tone"], "warn")
            self.assertIn("эффекты", result["lead"])

    def test_instant_part_is_not_added_to_recovery_and_can_be_lost(self):
        for line in ("25% of Recovery applied Instantly", "25% от восстановления применяется мгновенно"):
            old = flask(600, 3, mods=line)
            result = review(flask(690, 3), old)
            self.assertEqual(row(result, "За глоток"), ["600", "690", "+90"])
            self.assertEqual(row(result, "Сразу"), ["150", "0", "-150"])
            self.assertEqual(result["tone"], "warn")
            self.assertIn("сразу", result["lead"])

    def test_instant_and_zero_time_have_no_fictitious_per_second_value(self):
        instant = flask(500, None, mods="Instant Recovery")
        result = review(instant, flask(700))
        self.assertEqual(row(result, "В среднем"), ["140", "—", "—"])
        self.assertEqual(row(result, "Сразу"), ["0", "500", "+500"])
        self.assertEqual(result["tone"], "warn")
        self.assertEqual(review(flask(600, None, mods="Мгновенное восстановление"), instant)["tone"], "good")
        broken = review(flask(800, 0), flask())
        self.assertEqual(row(broken, "В среднем"), ["142", "—", "—"])
        self.assertTrue(broken["incomplete"])


class Verdicts(unittest.TestCase):
    def test_old_life_flask_shows_direction_and_real_numbers_but_never_guesses_suffix(self):
        old = legacy()
        previous = copy.deepcopy(old)
        result = review(flask(840, 4, mods="24% increased Charges gained"), old)
        self.assertEqual(old, previous)
        self.assertTrue(result["is_flask"])
        self.assertTrue(result["incomplete"])
        self.assertEqual(result["verdict"], "Находка лучше по цифрам")
        self.assertEqual(result["tone"], "warn")
        self.assertIn("+130 здоровья", result["lead"])
        self.assertIn("+68 здоровья/с", result["lead"])
        self.assertEqual(row(result, "Глотков"), ["7", "7", "0"])
        self.assertEqual(row(result, "Бонус"), ["—", "24%", "—"])
        self.assertNotIn("sample", result)
        self.assertNotIn("personal", result)

    def test_old_mana_flask_shows_tradeoff_for_slower_recovery(self):
        result = review(flask(285, 3.5, mana=True), legacy(True), "Flask2")
        self.assertEqual(row(result, "В среднем"), ["108,4", "81,43", "-26,97"])
        self.assertIn("+14 маны", result["lead"])
        self.assertIn("-26,97 маны/с", result["lead"])
        self.assertEqual(result["verdict"], "Есть плюсы и потери")
        self.assertEqual(
            review(flask(150, 3, mana=True), legacy(True), "Flask2")["verdict"], "Текущий лучше по цифрам"
        )

    def test_longer_duration_by_itself_is_not_an_upgrade(self):
        quick, slow = flask(500, 2), flask(500, 4)
        self.assertEqual(review(quick, slow)["tone"], "good")
        self.assertEqual(review(slow, quick)["verdict"], "Лучше оставить текущий")
        self.assertEqual(review(quick, quick)["tone"], "neutral")
        # Больше общий объём при том же темпе. Само время не даёт штраф.
        self.assertEqual(review(flask(1000, 4), quick)["tone"], "good")

    def test_charge_capacity_and_cost_have_distinct_meanings(self):
        mixed = review(flask(800, 4, capacity=69), flask())
        self.assertEqual(mixed["tone"], "warn")
        self.assertIn("на 1 глоток меньше", mixed["lead"])
        expensive = review(flask(800, 4, capacity=90, cost=12), flask())
        self.assertEqual(row(expensive, "Глотков"), ["7", "7", "0"])
        self.assertEqual(row(expensive, "На единицу"), ["71", "66,67", "-4,33"])
        self.assertEqual(expensive["tone"], "warn")

    def test_missing_headers_are_not_treated_as_zero(self):
        for candidate in (flask(840, capacity=None), flask(840, None)):
            result = review(candidate, flask())
            self.assertEqual(result["tone"], "warn")
            self.assertIn("+130", result["lead"])
        for invalid in ("Recovers 999 Mana over 4 Seconds", "Recovers 900 Life over 3 Seconds if poisoned"):
            item = make_item("Life Flasks", props=invalid)
            self.assertEqual(review(item, flask())["verdict"], "Не хватает данных")
        self.assertEqual(review(flask(), None)["verdict"], "Нет надетого флакона")

    def test_level_and_identification_gates_and_unique_effects(self):
        current = flask()
        self.assertEqual(review(flask(900, req="Level 71"), current)["verdict"], "Пока рано")
        self.assertEqual(review(flask(900), current, level=0)["verdict"], "Проверь уровень")
        self.assertEqual(review(flask(900, req="Level 5, 35 (unmet) Str"), current)["tone"], "bad")
        self.assertEqual(review(flask(900, mods="Unidentified"), current)["rows"], [])
        self.assertEqual(review(flask(mana=True), current)["rows"], [])
        unique = flask(950, rarity="Unique")
        for new, old in ((unique, current), (current, unique)):
            result = review(new, old)
            self.assertEqual(result["tone"], "warn")
            self.assertIn("Уникальный", result["lead"])
        charm = make_item("Charms", props="Lasts 3 Seconds")
        self.assertEqual(review(charm, charm, "Charm1")["verdict"], "Проверь эффект")


if __name__ == "__main__":
    unittest.main()
