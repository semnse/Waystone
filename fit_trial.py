"""Full-process smoke test with an invented character; no real game, clipboard or profile."""

import json
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

import affix_language
import pob_runtime
import wardrobe
from rehearsal import fixture, ring
from session import Session


def example():
    equipment = {
        "Weapon 1": (
            "Corroded Longsword",
            "80% increased Physical Damage\nAdds 8 to 12 Physical Damage\n10% increased Attack Speed\n+20 to Strength",
        ),
        "Ring 1": ("Iron Ring", "+40 to maximum Life\n+25% to Fire Resistance"),
        "Ring 2": ("Iron Ring", "+25 to maximum Life\nAdds 4 to 8 Physical Damage to Attacks"),
        "Helmet": (
            "Rusted Greathelm",
            "+183 to Accuracy Rating\n+20% to Fire Resistance\n+53 to maximum Life\n+25 to Dexterity",
        ),
        "Boots": (
            "Rough Greaves",
            "15% increased Movement Speed\n+20% to Fire Resistance\n+44 to maximum Life\n+25 to Dexterity",
        ),
        "Gloves": (
            "Stocky Mitts",
            "10% increased Attack Speed\n+22% to Fire Resistance\n+35 to maximum Life",
        ),
        "Body Armour": (
            "Rusted Cuirass",
            "+52 to maximum Life\n+18% to Fire Resistance\n+100 to Armour\n+21 to Strength",
        ),
        "Belt": ("Rawhide Belt", "+15 to Strength\n+78 to maximum Life\n+30% to Fire Resistance"),
    }
    items, slots = [], []
    for i, (slot, (base, mods)) in enumerate(equipment.items(), 1):
        prefix = "1\nAdds 1 to 4 Physical Damage to Attacks" if "Ring" in slot else "0"
        items.append(
            f'<Item id="{i}">\nRarity: RARE\nTest Item\n{base}\nItem Level: 57\nImplicits: {prefix}\n{mods}\n</Item>'
        )
        slots.append(f'<Slot itemId="{i}" name="{slot}"/>')
    return f"""<PathOfBuilding2>
      <Build level="57" className="Duelist" mainSocketGroup="1" characterLevelAutoMode="false" targetVersion="0_1" ascendClassName="None"/>
      <Items activeItemSet="1" weaponSet="1">{"".join(items)}<ItemSet id="1" weaponSet="1">{"".join(slots)}</ItemSet></Items>
      <Skills activeSkillSet="1"><SkillSet id="1">
        <Skill enabled="true" mainActiveSkill="1" set1="true" set2="true" set3="true">
          <Gem nameSpec="Cyclone" skillId="CyclonePlayer" gemId="Metadata/Items/Gem/SkillGemCyclone" variantId="Cyclone" level="12" quality="0" enabled="true"/>
        </Skill>
        <Skill enabled="true" mainActiveSkill="1" set1="true" set2="true" set3="true">
          <Gem nameSpec="Charged Slash" skillId="ChargedSlashPlayer" gemId="Metadata/Items/Gems/SkillGemChargedSlash" variantId="ChargedSlash" level="12" quality="0" enabled="true"/>
        </Skill>
      </SkillSet></Skills>
      <Tree activeSpec="1"><Spec classId="3" classInternalId="3" ascendClassId="0" treeVersion="1_0" nodes="50986"/></Tree>
    </PathOfBuilding2>"""


def _test_dictionary(engine_home, root):
    """The portable package keeps the verified bilingual dictionary outside the EXE."""
    path = Path(engine_home) / affix_language.FILENAME
    if not path.is_file():
        return
    with path.open("rb") as stream:
        packed = stream.read(512 * 1024 + 1)
    affix_language.verify(packed)
    (root / affix_language.FILENAME).write_bytes(packed)


def run(app, window_type, engine_home, out):
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        _test_dictionary(engine_home, root)
        planner, log = fixture(root)
        log.write_text(log.read_text(encoding="utf8").replace("level 41", "level 57"), encoding="utf8")
        s = Session(root, planner, log)
        w = window_type(s, testing=True)
        w.calculator.root = pob_runtime.directory(engine_home)
        for win in (w, w.overlay):
            win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        w.resize(925, 635)
        w.show()
        w.pin_panel()
        w.go(3)
        kit = wardrobe.KitDialog(w)
        kit.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        kit.show()
        kit.present(wardrobe.preview_code(example()))
        kit.use_build.setChecked(True)
        kit.remember.setChecked(True)
        kit.confirm.setChecked(True)
        kit.apply()
        assert kit.applied == 8 and s.build_model, kit.hint.text()
        reopened = Session(root, planner, log)
        assert (
            reopened.build_model and reopened.focus_skill == s.focus_skill and reopened.model_changes() == {}
        )
        w.refresh_screen(False)

        def settle():
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                app.processEvents()
                if not w.calculator.pending:
                    break
                time.sleep(0.01)
            app.processEvents()
            assert not w.calculator.pending and not w.calculator.failed, w.calculator.status
            return s.comparison() or {}

        def capture(win, name):
            app.processEvents()
            assert win.grab().save(str(out / (name + ".png")))

        try:
            en = (
                ring("Upgrade", 50).replace(
                    "+50", "Adds 1 to 4 Physical Damage to Attacks (implicit)\n--------\n+50"
                )
                + "\nAdds 5 to 10 Physical Damage to Attacks"
            )
            ru = "Класс предмета: Кольца\nРедкость: Редкий\nОбновление\nЖелезное кольцо\n--------\nТребуется: Уровень 10\n--------\nУровень предмета: 70\n--------\nДобавляет от 1 до 4 физического урона к атакам (собственное свойство)\n--------\n+50 к максимуму здоровья\nДобавляет от 5 до 10 физического урона к атакам"
            before = s.path.read_bytes()
            w.inspect(en)
            one = settle()
            assert s.slot == "Ring2" and one.get("model"), w.calculator.status
            assert one["decision"]["title"] == "Надень вместо кольца II", one["decision"]
            capture(w.overlay, "english")
            capture(w, "comparison")
            w.inspect(ru)
            two = settle()
            assert s.slot == "Ring2" and two["model"] == one["model"]
            assert s.path.read_bytes() == before
            capture(w.overlay, "russian")
            w.change_slot("Ring1")
            assert (s.comparison() or {})["decision"]["action"] == "block"
            capture(w.overlay, "unsafe")
            w.change_fit(group=2)
            hit = settle()
            assert s.slot == "Ring1" and hit["model"]["unit"] == "за удар"
            w.change_fit(group=1)
            settle()
            w.change_slot("Ring2")
            w.inspect(ru, True)
            settle()
            assert s.items["Ring2"]["name"] == "Обновление"
            reopened = Session(root, planner, log)
            assert "Ring2" in (reopened.model_changes() or {})
            w.inspect(en)
            same = settle()
            assert s.slot == "Ring2" and same["model"]["damage"] == 0, (s.slot, same["model"]["damage"])
            w.undo_gear()
            restored = settle()
            assert restored["model"] == one["model"]
            assert Session(root, planner, log).model_changes() == {}
            assert "PathOfBuilding2" not in s.path.read_text(encoding="utf8")
            result = {
                "verified": True,
                "automatic_restore": True,
                "en_ru_identical": True,
                "slot": "Ring2",
                "main": one["model"],
                "other": hit["model"],
                "undo": True,
                "display": [label.text() for label in w.overlay.findChildren(QLabel) if label.isVisible()],
            }
            (out / "result.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
            )
        finally:
            w.close()
    return 0
