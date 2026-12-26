"""Hidden self-test with either generated fixtures or a local planner, always in a disposable profile."""

import json
import tempfile
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea

import guides
import journey as j
from design import ElidedLabel
from session import Session

BLADE = """Item Class: Two Hand Swords
Rarity: Rare
Oak Edge
Corroded Longsword
--------
Physical Damage: 28-52 (augmented)
Attacks per Second: 1.40
--------
Requirements:
Level: 1
Str: 24
Dex: 12
--------
Item Level: 34
--------
+18% to Cold Resistance"""
NEW = BLADE.replace("Oak Edge", "Dusk Sever").replace("28-52", "45-89").replace("18% to Cold", "12% to Fire")


def atlas_frame(active=(43159, 56321, 23851), size=(1280, 720), zoom=0.39, origin=None):
    """Plain geometric test chart, no game artwork or actual player screenshots."""
    from PySide6.QtGui import QColor, QImage, QPainter, QPen

    import atlas_scan

    width, height = size
    chart = QImage(width, height, QImage.Format.Format_RGBA8888)
    chart.fill(QColor("#111b2a"))
    p = QPainter(chart)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    x, y = origin or (width / 2, height * 0.91)
    layout = atlas_scan.Placement(x, y, zoom)
    selected = set(active) | {0}
    for a, b in atlas_scan.LINKS:
        lit = a in selected and b in selected
        p.setPen(QPen(QColor("#ffce60" if lit else "#44566a"), max(1, zoom * (11 if lit else 6))))
        p.drawLine(QPoint(*layout.point(a)), QPoint(*layout.point(b)))
    for key in atlas_scan.CENTRES:
        pos = QPoint(*layout.point(key))
        r = max(5, round(zoom * 56))
        p.setBrush(QColor("#785636" if key in selected else "#253143"))
        p.setPen(QPen(QColor("#ffda7d" if key in selected else "#9cabb9"), max(1, zoom * 7)))
        p.drawEllipse(pos, r, r)
        p.setBrush(QColor("#ffdb87" if key in selected else "#869cb1"))
        p.drawEllipse(pos, r // 4, r // 4)
    p.end()
    return chart


def fixture(root):
    """Make the same miniature campaign and log on every PC. Do not discover game files."""
    planner = root / "planner"
    planner.mkdir()
    base = "Metadata/Items/Gems/"
    for index, title in enumerate(("Lvl 1-23", "Lvl 23-46", "Lvl 46-65", "Early Endgame", "Endgame")):
        names = ["ChargedSlash", "BloodiedBlade", "Cyclone", "BladeConduit"]
        if index >= 2:
            names.extend(["Worldcutter", "EchoingStrikes", "BloodRage"])
        skills: list[dict[str, str | list[str]]] = [{"id": base + "SkillGem" + name} for name in names]
        skills[0]["support_skills"] = [
            base + "SupportGem" + tag for tag in ("LightningInfusion", "PrimalArmamentTwo", "MartialTempo")
        ]
        data = {
            "name": title + " - Demo",
            "author": "Ronarray",
            "link": guides.SOURCE,
            "passives": ["rage3", "rage2", "rage1", "rage6"],
            "skills": skills,
            "inventory_slots": [
                {"inventory_id": slot, "additional_text": name}
                for slot, name in (
                    ("Weapon1", "Corroded Longsword"),
                    ("Ring1", "Iron Ring"),
                    ("Ring2", "Iron Ring"),
                )
            ],
        }
        (planner / f"demo-{index}.build").write_text(json.dumps(data), encoding="utf8")
    log = root / "Client.txt"
    events = [
        ("INFO", ": Demo (Master at Arms) is now level 41"),
        ("DEBUG", 'Generating level 40 area "G3_8" with seed 101'),
        ("INFO", "[SCENE] Set Source [The Drowned City]"),
        ("INFO", "Successfully allocated passive skill id: rage3, name: Maximum Rage"),
        ("INFO", "Successfully allocated passive skill id: rage2, name: Maximum Rage"),
    ]
    log.write_text(
        "".join(
            f"2026/12/13 00:00:0{i} 101 3ef23181 [{kind} Client 7] {body}\n"
            for i, (kind, body) in enumerate(events)
        ),
        encoding="utf8",
    )
    return planner, log


def ring(name, life):
    return (
        f"Item Class: Rings\nRarity: Rare\n{name}\nIron Ring\n--------\nRequires: Level 10\n"
        f"--------\nItem Level: 70\n--------\n+{life} to maximum Life"
    )


def ring_check(w, capture):
    """One new ring improves slot I but downgrades slot II. Confirm both controls agree."""

    def click(label):
        button = next(
            b
            for b in w.overlay.findChildren(QPushButton)
            if b.isVisible() and (b.accessibleName() == label or b.text() == label)
        )
        button.click()

    w.overlay.select(2)
    w.inspect(ring("Amber Band", 10), True)
    w.inspect(ring("Jade Loop", 60), True, True)
    w.inspect(ring("Twilight Band", 35))
    assert "+25" in w.overlay.message
    click("Кольцо II")
    assert w.s.slot == "Ring2" and "-25" in w.overlay.message and "+25" not in w.overlay.message
    capture(w.overlay, "ring-second")
    capture(w, "ring-window")
    click("Уже надето")
    assert w.s.items["Ring2"]["name"] == "Twilight Band"
    click("Отменить")
    assert w.s.items["Ring2"]["name"] == "Jade Loop" and w.s.items["Ring1"]["name"] == "Amber Band"
    capture(w.overlay, "ring-undo")
    w.overlay.clear()
    assert w.overlay.mode == 2 and not w.overlay.message


def login_check(w, capture):
    """Replay a login only in the disposable fixture profile, never in an installed game's log."""
    s = w.s
    test_log = s.home / "Client.txt"
    if s.track.path != test_log or not test_log.is_relative_to(Path(tempfile.gettempdir())):
        raise RuntimeError("Expected a synthetic log inside a disposable profile")
    original = s.path.read_bytes()
    w.inspect(ring("Previous Find", 25))
    w.go(4)
    w.overlay.select(2)
    with test_log.open("ab") as stream:
        for line in (
            "Connected to test.login.pathofexile2.com in 21ms.",
            ": You have entered The Drowned City.",
        ):
            stream.write(f"2026/12/13 00:02:06 101 3ef23181 [INFO Client 7] {line}\n".encode())
    w.poll()
    assert s.awaiting_hero and s.candidate is None and s.undo is None
    capture(w, "login")
    capture(w.overlay, "login-hud")
    w.inspect(ring("New Find", 30), True)
    assert s.candidate and s.path.read_bytes() == original
    capture(w.overlay, "login-item")
    next(b for b in w.overlay.findChildren(QPushButton) if b.isVisible() and b.text() == "Это я").click()
    assert not s.awaiting_hero and s.path.read_bytes() == original
    assert "New Find" in w.overlay.message and "+20" in w.overlay.message
    capture(w.overlay, "login-resumed")
    w.overlay.clear()


def impact_check(w, capture):
    """A stronger-looking ring can leave another item below its requirement."""
    from impact_view import HeroDialog

    s = w.s
    coat = (
        "Item Class: Body Armours\nRarity: Rare\nStone Guard\nRusted Cuirass\n--------\n"
        "Armour: 240\n--------\nRequires: Level 35, 88 Str\n--------\nItem Level: 45\n--------\n+22 to maximum Life"
    )
    old = ring("Copper Pact", 20) + "\n+35% to Cold Resistance\n+12 to Strength"
    new = (
        ring("Storm Spirit", 80)
        + "\n+10% to Cold Resistance\n+2 to Strength\n+10 to maximum Mana\n15% increased Attack Speed"
    )
    w.inspect(coat, True)
    w.inspect(old, True)
    w.inspect(new)
    # This exercise is about removing Copper Pact, even when fitting selects
    # the safer second ring. Keep the original risk checks on the first slot.
    w.change_slot("Ring1")
    first = s.comparison()
    assert first and "98" in first["lead"] and not first["effect"]["damage_pct"]
    capture(w.overlay, "no-stats")
    dlg = HeroDialog(w)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dlg.show()
    for name, value in (("str", 92), ("cold", 82), ("cold_cap", 75)):
        dlg.fields[name].setText(str(value))
    capture(dlg, "hero-inputs")
    dlg.finish()
    assert dlg.result() and s.set_sheet(dlg.values)
    w.refresh_screen(False)
    result = s.comparison()
    assert result and "Stone Guard" in result["lead"]
    assert result["effect"]["damage_pct"]["cold"] == 72 and not result["personal"]
    assert result["conditional"][0]["delta"] == 40
    capture(w, "impact")
    capture(w.overlay, "impact-hud")
    s.set_sheet({"str": 120, "cold": 110, "cold_cap": 75})
    w.refresh_screen(False)
    spare = s.comparison()
    assert spare and spare["effect"]["damage_pct"]["cold"] == 0 and "cold" in spare["reserve"]
    capture(w.overlay, "spare")
    w.equip()
    assert s.stale
    w.undo_gear()
    assert not s.stale
    w.inspect(ring("Moon Coil", 20) + "\n+28% to Cold Resistance", True)
    s.set_sheet({"fire": 89, "cold": 97, "fire_cap": 75, "cold_cap": 75})
    w.inspect(ring("Dawn Loop", 70) + "\n+8% to Fire Resistance\n+12% to Cold Resistance")
    w.change_slot("Ring1")
    for root in (w.view, w.overlay):
        answers = " ".join(q.text() for q in root.findChildren(QLabel) if q.isVisible())
        assert "запас 22 → 6" in answers and "запас 14 → 22" in answers
        assert "потерь по карточке нет" not in answers
    capture(w.overlay, "resistance-spare")
    capture(w, "resistance-details")
    s.set_sheet({"fire": 89, "cold": 90, "fire_cap": 75, "cold_cap": 75})
    w.refresh_screen(False)
    harms = s.comparison()
    assert harms and harms["decision"]["action"] == "block" and harms["effect"]["damage_pct"]["cold"] == 4
    capture(w.overlay, "resistance-crossing")
    s.set_sheet({})
    w.inspect(ring("Training Ring", 55) + "\n+55 to maximum Mana", True)
    for n in range(1, 13):
        life = (7 + n) * (-1 if n % 2 else 1)
        mana = n if n % 4 < 2 else -n
        s.examine(ring("Training Pair", 55 + life) + f"\n+{55 + mana} to maximum Mana")
        s.select_slot("Ring1")
        assert s.vote(life > 0)
    w.inspect(ring("Other Ring", 68) + "\n+48 to maximum Mana")
    w.change_slot("Ring1")
    trained = s.comparison()
    assert trained and trained["personal"]["direction"] == 1
    assert trained["verdict"] == "Есть плюсы и потери"
    capture(w.overlay, "personal-hud")
    QApplication.processEvents()
    section = next(q for q in w.view.findChildren(QLabel) if q.isVisible() and q.text() == "Личный прогноз")
    w.view.ensureWidgetVisible(section, 10, 150)
    capture(w, "personal")
    w.inspect(ring("Conditional", 75) + "\n+20 to maximum Mana while moving")
    w.change_slot("Ring1")
    partial = s.comparison()
    assert partial and partial["incomplete"] and not partial["personal"]
    capture(w, "unknown")
    s.clear_choices()
    assert not s.history
    context_check(w, capture)


def context_check(w, capture):
    """Keep simultaneous blockers visible in both views, even in the compact window."""
    s = w.s

    def texts(root, cls: type[QLabel] | type[QPushButton] = QLabel):
        QApplication.processEvents()
        return [q.text() for q in root.findChildren(cls) if q.isVisible()]

    w.inspect(ring("Copper Crown", 45) + "\n+23% to Cold Resistance\n+15 to Strength\n+26 to Spirit", True)
    w.inspect(ring("Desert Ring", 89), True, True)
    s.set_priorities(["life"])
    s.set_sheet({"cold": 83, "str": 95, "str_min": 87, "free_spirit": 8})
    found = ring("Glacial Band", 108) + (
        "\n+5% to Cold Resistance\n+5 to Strength\n+3 to Spirit\n+12% to Fire Resistance while moving"
    )
    w.inspect(found)
    w.change_slot("Ring1")
    risk = s.comparison()
    assert risk and risk["incomplete"] and not risk["personal"] and not risk["sample"]
    assert len(risk["effect"]["risks"]) == 3  # Body armour, reservation, skill floor.
    assert risk["effect"]["damage_pct"] == {"cold": 40}
    for root in (w.overlay, w.view):
        text = " ".join(texts(root))
        assert "Часть свойств не учтена" in text and "холодом +40%" in text
    capture(w.overlay, "mixed-risk")
    w.inspect(found.replace("Level 10", "Level 50"))
    w.change_slot("Ring1")
    level = s.comparison()
    assert level and level["equip_error"]
    for root in (w.overlay, w.view):
        assert any("Нужен уровень 50, сейчас 41" in line for line in texts(root))
        assert not {"Уже надето", "Запомнить как надетую"}.intersection(texts(root, QPushButton))
    capture(w.overlay, "level-block")
    capture(w, "level-window")
    w.inspect(BLADE, True)
    s.set_priorities(["pdps"])
    s.set_sheet({"cold": 102, "str": 83, "dex": 65, "weapon_set": 2, "cold_cap": 86, "free_spirit": 38})
    w.inspect(BLADE.replace("28-52", "48-62").replace("18%", "11%"))
    wrong = s.comparison()
    assert wrong and not wrong["thresholds"] and not wrong["sample"] and not wrong["personal"]
    for root in (w.overlay, w.view):
        text = " ".join(texts(root))
        assert wrong["effect"]["set_mismatch"] in text and "93%" not in text
    assert "Уже надето" in texts(w.overlay, QPushButton)
    capture(w.overlay, "set-hud")
    capture(w, "set-window")
    kit_and_zone_check(w, capture)


def kit_and_zone_check(w, capture):
    """Exercise the packaged font, bundle preview and side quest UI without reading the clipboard."""
    import wardrobe
    from design import hud_font

    s = w.s
    assert w.testing and hud_font() == "Golos Text"
    assert s.track.path == s.home / "Client.txt" and s.home.is_relative_to(Path(tempfile.gettempdir()))
    before = dict(s.items)
    w.kit.start()
    assert w.kit.active and w.kit.clip is None
    w.kit.add(ring("Gold Circle", 52))
    w.kit.add(ring("Silver Circle", 37))
    w.kit.add(BLADE)
    capture(w.overlay, "collection")
    w.kit.stop()
    dialog = wardrobe.KitDialog(w)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dialog.show()
    capture(dialog, "kit")
    assert not dialog.apply_btn.isEnabled() and s.items == before
    dialog.confirm.click()
    dialog.apply_btn.click()
    assert dialog.applied == 3 and s.items["Ring2"]["name"] == "Silver Circle"
    dialog.deleteLater()
    w.kit.discard()
    w.undo_gear()
    assert before == s.items and not s.stale
    w.overlay.clear()
    dlg = wardrobe.KitDialog(w)
    dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dlg.show()
    capture(dlg, "kit-start")
    raw = """<PathOfBuilding2><Build level="41"/><Items activeItemSet="1">
    <Item id="1">
Rarity: RARE
Storm Bond
Gold Ring
Item Level: 42
LevelReq: 23
Implicits: 0
+62 to maximum Life
+16 to Dexterity
    </Item>
    <ItemSet id="1"><Slot name="Ring 1" itemId="1"/></ItemSet></Items></PathOfBuilding2>"""
    dlg.present(wardrobe.preview_code(raw))
    capture(dlg, "kit-pob")
    assert dlg.selected["Ring1"]["stats"]["life"] == 62
    dlg.present(
        wardrobe.preview_code(
            json.dumps(
                {
                    "character": {
                        "realm": "pc",
                        "name": "Demo",
                        "level": 41,
                        "equipment": [
                            {
                                "realm": "poe2",
                                "inventoryId": "Ring",
                                "name": "Azure Band",
                                "baseType": "Ruby Ring",
                                "typeLine": "Ruby Ring",
                                "rarity": "Rare",
                                "identified": True,
                                "ilvl": 43,
                                "explicitMods": ["+35 to maximum Life"],
                            }
                        ],
                    }
                }
            )
        )
    )
    capture(dlg, "kit-json")
    assert dlg.selected["Ring1"]["stats"]["life"] == 35
    dlg.reject()
    dlg.deleteLater()
    with s.track.path.open("ab") as log:
        for kind, body in (
            ("DEBUG", 'Generating level 41 area "G3_9" with seed 212'),
            ("INFO", "[SCENE] Set Source [Apex of Filth]"),
        ):
            log.write(f"2026/12/13 09:40:00 101 3ef23181 [{kind} Client 7] {body}\n".encode())
    w.poll()
    w.go(0)
    capture(w, "apex-home")
    assert s.qkey == "quest3.13"
    for mode, label in ((0, "route"), (2, "zone")):
        w.overlay.select(mode)
        capture(w.overlay, "apex-" + label)
        assert any("Cauldron Keeper" in q.text() for q in w.overlay.findChildren(QLabel) if q.isVisible())
    w.go(4)
    for key in ("zone", "important", "optional"):
        w.filter_tasks(key)
        capture(w, "campaign-" + key)
    w.filter_tasks("all")
    w.mark("quest3.13", True)
    assert s.qkey == "quest3.14" and not s.checks.get("quest3.28")
    capture(w.overlay, "after-idol")
    for scale in ("large", "small"):
        w.setting("hud_scale", scale)
        for mode in (0, 1, 2, 3, 4):
            w.overlay.select(mode)
            capture(w.overlay, f"font-{scale}-{mode}")
    w.setting("hud_scale", "normal")
    w.mark("quest3.28", True)
    w.overlay.select(2)
    capture(w.overlay, "after-mushrooms")
    assert not any("Cauldron Keeper" in q.text() for q in w.overlay.findChildren(QLabel) if q.isVisible())
    quick_check(w, capture)


def quick_check(w, capture):
    """A fake game answers one F5. Never copy, read a clipboard or send input from rehearsal."""
    assert w.testing and w.point.backend is None

    class FixtureCopy:
        def __init__(self):
            self.requests = 0
            self.reply: str | None = None

        def request(self):
            self.requests += 1
            return (17, 101), 3

        def read_new(self, window, seq):
            assert window == (17, 101) and seq == 3
            return self.reply

    live = FixtureCopy()
    w.setting("alt", False)
    w.point.backend = live
    old = (
        "Item Class: Life Flasks\nRarity: Magic\nPrudent Colossal Life Flask of the Continuous\n"
        "--------\nRecovers 710 Life over 5 Seconds\nConsumes 10 of 70 Charges on use\n"
        "Currently has 70 Charges\n--------\nRequires: Level 40\n--------\nItem Level: 43\n"
        "--------\n25% increased Charges gained\nRegenerate 0.1 Charges per Second"
    )
    new = (
        "Item Class: Life Flasks\nRarity: Magic\nGargantuan Life Flask of Renewal\n"
        "--------\nRecovers 840 Life over 4 Seconds\nConsumes 10 of 60 Charges on use\n"
        "Currently has 60 Charges\n--------\nRequires: Level 40\n--------\nItem Level: 43\n"
        "--------\n25% increased Charges gained"
    )
    mana = old.replace("Life", "Mana").replace("710", "271").replace("over 5", "over 2.5")
    try:
        w.inspect(mana, True)
        w.inspect(old, True)
        w.s.items["Flask1"].update(partial=True, unknown_count=2)
        w.s.items["Flask1"].pop("flask_bonuses", None)
        wand = BLADE.replace("Two Hand Swords", "Wands").replace("Oak Edge", "Storm Spire")
        w.inspect(wand)
        assert "Storm Spire" in w.overlay.message
        w.shortcut("inspect")
        w.point.timer.stop()
        assert w.point.pending and not w.s.candidate
        w.point.observe()
        w.point.pending = (*w.point.pending[:3], 0)
        w.point.observe()
        assert not w.s.candidate and "Storm Spire" not in w.overlay.message
        capture(w.overlay, "no-new-copy")
        for candidate, slot, tag in ((new, "Flask1", "life"), (mana, "Flask2", "mana")):
            live.reply = candidate
            w.shortcut("inspect")
            w.point.timer.stop()
            w.point.observe()
            r = w.s.comparison()
            assert r and r.get("is_flask") and w.s.slot == slot
            assert "Storm Spire" not in w.overlay.message
            if slot == "Flask1":
                assert "+130" in w.overlay.message and "+68" in w.overlay.message
            capture(w.overlay, "flask-" + tag)
            capture(w, "flask-" + tag + "-window")
        assert live.requests == 3
    finally:
        w.point.cancel()
        w.point.backend = None
    tier_check(w, capture)


TIER_BOOTS = """Item Class: Boots
Rarity: Rare
Dusk Road
Lizardscale Boots
--------
Evasion Rating: 143
--------
Requires: Level 31
--------
Item Level: 38
--------
+85 to maximum Life
20% increased Movement Speed
+14% to Lightning Resistance"""


def tier_check(w, capture):
    from tier_view import NOW, TierDialog

    s = w.s
    assert w.testing
    w.s.set_priorities(["life", "move_speed"])
    w.inspect(
        TIER_BOOTS.replace("Dusk Road", "Ember Trail")
        .replace("+85", "+71")
        .replace("20%", "15%")
        .replace("+14%", "+24%"),
        True,
    )
    w.inspect(TIER_BOOTS)
    dialog = TierDialog(w, NOW)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dialog.show()
    if not s.catalog.index:
        capture(dialog, "offline-catalog")
        assert dialog.download.isEnabled()
    else:
        r = s.comparison()
        assert r
        rows = r["affixes"]["rows"]
        assert [z["tier"] for z in rows] == [4, 4, 7]
        assert rows[0]["room"] == [14] and rows[0]["next"]["level"] == 46
        capture(w.overlay, "tiers-hud")
        capture(w, "tiers-compare")
        capture(dialog, "tiers")
        dialog.library_mode(r["affixes"]["base"], rows[0]["mod"], 38)
        capture(dialog, "mod-library")
        shelf = dialog.library
        assert shelf
        shelf.level.setValue(37)
        assert shelf.showing[shelf.listing.currentRow()]["id"] == rows[0]["mod"]["id"]
        assert any(
            "Для T4 нужен уровень предмета от 38" in q.text() for q in shelf.detail.findChildren(QLabel)
        )
        capture(dialog, "mod-below-threshold")
        shelf.level.setValue(38)
        assert any("T4 подходит по уровню" in q.text() for q in shelf.detail.findChildren(QLabel))
        shelf.reset()
        shelf.search.setText("maximum Life")
        shelf.filter()
        assert shelf.showing
        capture(dialog, "mod-search")
        dialog.item_mode()
        dialog.show_card("Boots1")
        capture(dialog, "tier-saved")
        assert s.catalog.report(s.items["Boots1"])["source"] == "stored"
    dialog.reject()
    dialog.deleteLater()


def sync_check(w, capture):
    """Replay a numbered download and a partial replacement in the disposable fixture."""
    import zipfile

    from guide_update_view import UpdateDialog
    from guide_updates import check_source, local_file

    s = w.s
    assert (
        w.testing
        and s.track.path == s.home / "Client.txt"
        and s.home.is_relative_to(Path(tempfile.gettempdir()))
    )
    assert s.group and s.stage
    key = s.group
    stages = [json.loads(path.read_text(encoding="utf8")) for path in sorted(s.planner.glob("*.build"))]
    assert len(stages) == 5

    def zipped(name, items):
        path = s.home / name
        with zipfile.ZipFile(path, "w") as z:
            for i, stage in enumerate(items):
                z.writestr(f"{i}.build", json.dumps(stage))
        return path

    w.go(6)
    dialog = UpdateDialog(w)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    dialog.show()
    capture(dialog, "update-start")
    first = zipped("Cyclone.zip", stages)
    state = check_source(s.updates.root, s.builds, s.updates.initial(key, s.builds), local_file(first), True)
    w.guide_sync.apply_to_window(key, s.updates.save(state))
    original = next(skill for skill in s.skills if skill["name"] == "Charged Slash")
    checked = j.gem_key(original)
    assert s.mark(checked, True)
    stages[1]["skills"][0]["support_skills"].append("Metadata/Items/Gems/SupportGemFastForward")
    stages[1]["passives"].append("rage7")
    zipped("Cyclone (1).zip", stages)
    state = check_source(s.updates.root, s.builds, state, force=False)
    w.guide_sync.apply_to_window(key, s.updates.save(state))
    assert "rage7" in s.targets and s.profile == "generic" and s.stage["title"] == "Lvl 23-46"
    dialog.refresh_view()
    capture(dialog, "update-changes")
    w.overlay.select(1)
    w.go(2)
    capture(w.overlay, "update-support")
    capture(w, "update-support-full")
    for root in (w.overlay, w.view):
        assert any(
            q.isVisible() and "Добавлено   ·   Compressed Duration" in q.text()
            for q in root.findChildren(QLabel)
        )
    zipped("Cyclone (2).zip", stages[:2])
    state = check_source(s.updates.root, s.builds, state, force=False)
    w.guide_sync.apply_to_window(key, s.updates.save(state))
    dialog.refresh_view()
    assert state["risks"] and not dialog.install.isEnabled() and len(s.builds) == 5
    capture(dialog, "update-review")
    w.guide_sync.action(key, "undo")
    dialog.refresh_view()
    assert "rage7" not in s.targets and s.profile == "cyclone" and s.updates.states[key]["paused"]
    assert s.checks[checked] and not any(row.get("support_change") for row in s.skills)
    assert s.mark(checked, False)
    capture(dialog, "update-undo")
    dialog.reject()
    dialog.deleteLater()
    advice_check(w, capture)


def advice_check(w, capture):
    """Exercise a cold start, clicks, optional on-kill recovery and opposite weapon advice."""
    s = w.s
    assert (
        w.testing
        and s.track.path == s.home / "Client.txt"
        and s.home.is_relative_to(Path(tempfile.gettempdir()))
    )
    s.set_sheet({})
    s.set_priorities([])
    old = (
        BLADE.replace("28-52", "47-86")
        .replace("1.40", "1.39")
        .replace(
            "Attacks per Second:",
            "Elemental Damage: 3-6, 10-21\nCritical Hit Chance: 5%\nAttacks per Second:",
        )
        .replace("+18% to Cold Resistance", "Gain 9 Life per enemy killed\nGain 5 Mana per enemy killed")
    )
    w.inspect(old, True)
    better = old.replace("Oak Edge", "Sun Crest").replace("47-86", "66-106").replace("1.39", "1.50")
    cases = [
        ("upgrade", better, "take"),
        ("weaker", better.replace("66-106", "20-50"), "keep"),
        ("partial", better + "\n10% increased Attack Speed while moving", "wait"),
        ("requires", better.replace("Str: 24", "Str: 110"), "wait"),
    ]
    for name, card, action in cases:
        w.inspect(card)
        result = s.comparison()
        assert result and result["decision"]["action"] == action
        for root in (w.overlay, w.view):
            assert any(
                q.text() == result["decision"]["title"] for q in root.findChildren(QLabel) if q.isVisible()
            )
        capture(w.overlay, "advice-" + name)
        if name == "upgrade":
            capture(w, "advice-window")
            assert result["personal"]["count"] == 0
            assert not any(
                b.isVisible() and b.accessibleName() == "Взял бы" for b in w.overlay.findChildren(QPushButton)
            )
            w.equip()
            assert len(s.history) == 1 and s.history[0].get("auto") is True
            capture(w.overlay, "learned-swap")
            w.undo_gear()
            assert not s.history and s.items["Weapon1"]["name"] == "Oak Edge"
            assert s.set_auto_learn(False)
            w.inspect(card)
            for n in range(2):
                vote = next(
                    b
                    for b in w.overlay.findChildren(QPushButton)
                    if b.isVisible() and b.accessibleName() == "Взял бы"
                )
                vote.click()
                QApplication.processEvents()
                assert len(s.history) == 1 - n
                if not n:
                    capture(w.overlay, "advice-vote")
            assert s.items["Weapon1"]["name"] == "Oak Edge"
            assert s.set_auto_learn(True)
    s.set_priorities(["pdps", "edps"])
    w.inspect(better.replace("3-6, 10-21", "1-2"))
    result = s.comparison()
    assert result and result["decision"]["action"] == "keep"
    assert "Стих." in result["decision"]["why"]
    for root in (w.overlay, w.view):
        assert result["decision"]["why"] in [q.text() for q in root.findChildren(QLabel) if q.isVisible()]
    capture(w.overlay, "advice-priority-loss")
    s.set_priorities(["crit"])
    w.inspect(old.replace("Oak Edge", "Sun Crest").replace("5%", "7%"))
    result = s.comparison()
    assert result and result["decision"]["action"] == "take"
    assert "Шанс крит. удара +2" in result["decision"]["why"]
    capture(w.overlay, "advice-critical")
    s.set_priorities([])
    w.inspect(old + "\n+18% to Cold Resistance", True)
    w.inspect(better.replace("Str: 24", "Str: 110") + "\n+7% to Cold Resistance")
    result = s.comparison()
    assert result and result["decision"]["action"] == "wait"
    labels = [q.text() for q in w.overlay.findChildren(QLabel) if q.isVisible()]
    assert any("110" in line for line in labels) and any("86%" in line for line in labels)
    capture(w.overlay, "advice-two-checks")
    w.go(5)
    QApplication.processEvents()
    w.view.verticalScrollBar().setValue(w.view.verticalScrollBar().maximum())
    capture(w, "exit-settings")
    navigation_check(w, capture)


def navigation_check(w, capture):
    """The optional boss, map and actual exit must be readable before any checkmarks."""
    s = w.s
    assert w.testing and s.track.path == s.home / "Client.txt"
    assert s.home.is_relative_to(Path(tempfile.gettempdir()))

    def arrive(zone):
        with s.track.path.open("ab") as log:
            log.write(
                f"2026/12/13 10:15:30 101 3ef23181 [INFO Client 7] [SCENE] Set Source [{zone}]\n".encode()
            )
        w.poll()
        assert s.snap["zone"] == zone

    initial = dict(s.checks)
    arrive("Kingsmarch")
    arrive("Whakapanu Island")
    w.go(4)
    w.filter_tasks("all")
    capture(w, "island-guide")
    for mode, name in enumerate(("route", "skills", "zone", "loot", "tree")):
        w.overlay.select(mode)
        capture(w.overlay, "island-" + name)
        labels = " ".join(q.text() for q in w.overlay.findChildren(QLabel) if q.isVisible())
        assert "Singing Caverns" in labels and "Diamora" in labels
        if mode in (0, 2):
            assert all(t in labels for t in ("Great White One", "Shark Fin", "Kaimana", "Petrified Pirate"))
    assert s.checks == initial
    w.overlay.select(0)
    w.mark_here("quest4.4", s.snap["zone"], s.context)
    assert s.qkey == "quest4.3"
    capture(w.overlay, "island-map")
    w.mark_here("quest4.4", s.snap["zone"], s.context, True)
    assert s.checks == initial
    arrive("Поющие пещеры")
    assert s.qkey == "quest4.5"
    capture(w.overlay, "island-caverns")
    arrive("Kingsmarch")
    assert s.qkey == "quest4.2" and "Shrike Island" in s.nav.go
    assert "Kaimana" not in s.nav.go and any("Kaimana" in x["short"] for x in s.nav.nearby)
    assert not any(x["key"] == "quest4.23" for x in s.nav.nearby)
    capture(w.overlay, "island-return")
    for place in ("Shrike Island", "Volcanic Warrens", "Solitary Confinement", "Kingsmarch"):
        arrive(place)
    assert s.qkey == "quest4.43" and "4/4" in s.nav.progress and s.checks == initial
    w.filter_tasks("route")
    capture(w, "islands-route")
    capture(w.overlay, "islands-visited")
    w.mark_here(s.qkey, s.snap["zone"], s.context)
    assert s.nav.travel and "Arastas" in s.nav.go
    w.mark_here("quest4.43", s.snap["zone"], s.context, True)
    for place in ("The Excavation", "Ngakanu", "Kingsmarch"):
        arrive(place)
    assert s.qkey == "quest4.45" and "Rhodri" in s.nav.go and s.checks == initial
    capture(w.overlay, "islands-reforge")
    arrive("Heart of the Tribe")
    arrive("Кингсмарш")
    assert s.qkey == "quest4.46" and "Oriath" in s.nav.go
    w.overlay.select(2)
    capture(w.overlay, "island-dock")
    take = next(
        b
        for b in w.overlay.findChildren(QPushButton)
        if b.isVisible() and b.accessibleName() == "Готово · quest4.6"
    )
    take.click()
    QApplication.processEvents()
    assert s.checks == {**initial, "quest4.6": True}
    w.overlay.select(0)
    capture(w.overlay, "island-claimed")
    assert not any("Kaimana" in q.text() for q in w.overlay.findChildren(QLabel) if q.isVisible())
    w.mark_here("quest4.6", s.snap["zone"], s.context, True)
    assert s.checks == initial
    w.filter_tasks("zone")
    capture(w, "island-turn-in")
    with s.track.path.open("ab") as log:
        for code, zone in (
            ("MapUniqueInitialTower", "Precursor Tower"),
            ("HideoutShoreline", "Shoreline Hideout"),
        ):
            log.write(
                f'2026/12/13 10:15:35 101 3ef23181 [DEBUG Client 7] Generating level 66 area "{code}" with seed 5\n'.encode()
            )
            log.write(
                f"2026/12/13 10:15:36 101 3ef23181 [INFO Client 7] [SCENE] Set Source [{zone}]\n".encode()
            )
    w.poll()
    w.overlay.select(0)
    assert s.qkey == "atlas.beacon" and "Precursor Beacon" in s.nav.short
    capture(w, "atlas-guide")
    capture(w.overlay, "atlas-beacon")
    w.atlas_tree_page()
    capture(w, "atlas-priorities")
    # This exercises the packaged recogniser without capturing the desktop.
    w.review_atlas(atlas_frame(), s.context)
    review = w.atlas_dialog
    assert review is not None and review.preview.chosen == {43159, 56321, 23851}
    capture(review, "atlas-import")
    assert s.checks == initial
    review.reject()
    QApplication.processEvents()
    assert s.checks == initial and w.atlas_dialog is None
    w.atlas_tree_page(5)
    capture(w, "atlas-access")
    w.set_act(0)
    w.mark_here(s.qkey, s.snap["zone"], s.context)
    assert s.qkey == "atlas.gateway"
    capture(w.overlay, "atlas-gateway")
    w.mark_here("atlas.beacon", s.snap["zone"], s.context, True)
    assert s.qkey == "atlas.beacon" and s.checks == initial
    arrive("Kingsmarch")
    stage_check(w, capture)
    # Finishing the story on the farms does not imply that Una received the lute.
    w.go(4)
    w.filter_tasks("zone")
    w.overlay.select(0)
    arrive("Ogham Farmlands")
    w.mark("quest1.40", True)
    arrive("Лагерь Клирфелл")
    assert s.qkey == "quest1.17" and "Ogham Village" in s.nav.go
    capture(w, "town-list")
    capture(w.overlay, "town-reward")
    w.mark_here("quest1.17", s.snap["zone"], s.context)
    assert s.qkey == "quest1.20" and s.checks["quest1.17"]
    capture(w.overlay, "town-onward")
    w.mark_here("quest1.17", s.snap["zone"], s.context, True)
    assert s.qkey == "quest1.17"
    w.mark("quest1.40", False)
    assert s.checks == initial
    arrive("Whakapanu Island")
    with s.track.path.open("ab") as log:
        log.write(
            b"2026/12/13 10:16:30 101 3ef23181 [INFO Client 7] : Demo (Master at Arms) is now level 46\n"
        )
    w.poll()
    capture(w.overlay, "island-new-stage")
    labels = " ".join(q.text() for q in w.overlay.findChildren(QLabel) if q.isVisible())
    assert all(t in labels for t in ("Этап изменился", "Great White One", "Singing Caverns"))
    arrive("Jungle Ruins")
    viewport_check(w, capture)
    placement_check(w, capture, arrive)


def placement_check(w, capture, arrive):
    """Exercise both controls and a windowed layout without opening or observing a game."""
    assert w.testing and w.keys is None and w.s.home.is_relative_to(Path(tempfile.gettempdir()))
    hud = w.overlay
    w.game = True
    w.game_rect = QRect(80, 42, 1366, 768)
    w.go(0)
    hud.select(0)
    arrive("Whakapanu Island")
    original = hud.pos()
    assert original == QPoint(102, 172)
    capture(hud, "placement-combat")
    arrive("Кингсмарш")
    centered = QPoint(80 + (1366 - hud.width()) // 2, 56)
    assert hud.docked and hud.pos() == centered
    capture(hud, "placement-town")
    control = next(b for b in hud.findChildren(QPushButton) if b.isVisible() and b.objectName() == "hudDock")
    control.click()
    assert not hud.docked and hud.pos() == original
    w.shortcut("dock")
    assert hud.pos() == centered
    arrive("Whakapanu Island")
    assert hud.pos() == original and not hud.docked
    w.panel_button.click()
    assert not hud.isVisible() and w.s.data["auto_hud"] is False
    capture(w, "panel-disabled")
    w.shortcut("cycle")
    assert not hud.isVisible()
    w.shortcut("toggle")
    assert hud.isVisible() and w.s.data["auto_hud"] is True
    hud.select(0)
    capture(w, "panel-enabled")
    w.game = False
    w.game_rect = None
    w.visibility()
    if not w.pinned:
        w.pin_panel()


def viewport_check(w, capture):
    """Check a long quest list and an item with competing effects after a stage change."""
    s, hud = w.s, w.overlay
    assert w.testing and s.home.is_relative_to(Path(tempfile.gettempdir()))

    def scroll():
        QApplication.processEvents()
        return next(q for q in hud.findChildren(QScrollArea, "hudScroll") if q.isVisible())

    hud.select(2)
    bar = scroll().verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(bar.maximum())
    capture(hud, "zone-bottom")
    previous = dict(s.checks)
    w.mark_here("quest3.47", s.snap["zone"], s.context)
    capture(hud, "zone-saved")
    assert s.checks == {**previous, "quest3.47": True}
    assert scroll().verticalScrollBar().value() > 0
    undo = next(b for b in hud.findChildren(QPushButton) if b.isVisible() and b.text() == "Отмена")
    assert not scroll().isAncestorOf(undo)
    undo.click()
    capture(hud, "zone-restored")
    assert s.checks == previous
    boots = ring("Silent Step", 22).replace("Rings", "Boots").replace("Iron Ring", "Leather Boots")
    w.inspect(boots.replace("Level 10", "Level 39, 87 Dex"), True)
    w.inspect(
        ring("Штормовой обод", 34)
        + "\n+28% to all Elemental Resistances\n+24% to Chaos Resistance\n+23 to Dexterity",
        True,
    )
    s.set_priorities(["life"])
    s.set_sheet(
        {"dex": 96, "dex_min": 85, "fire": 87, "cold": 95, "lightning": 82, "chaos": 76, "weapon_set": 1}
    )
    w.inspect(
        ring("Солнечный узел", 87) + "\n+7% to all Elemental Resistances\n+4 to Dexterity"
        "\n+20 to maximum Mana\n+10% increased Attack Speed while moving"
    )
    capture(hud, "defence-table")
    capture(w, "defence-full")
    risk = s.comparison()
    assert risk and not risk["personal"] and not risk["sample"]
    assert risk["effect"]["damage_pct"] == {"lightning": 56, "fire": 36, "cold": 4}
    assert risk["unknown"] == ["chaos"]
    for root in (hud, w.view):
        text = " ".join(q.text() for q in root.findChildren(QLabel) if q.isVisible())
        assert all(t in text for t in ("молнией +56%", "огнём +36%", "холодом +4%", "+53", "Не надевай"))
    hud.clear()
    assert scroll().verticalScrollBar().value() > 0


def stage_check(w, capture):
    """Exercise a friend's notes, a pinned range and a hole without touching the real planner."""
    from library import save_notes

    s = w.s
    assert w.testing and s.home.is_relative_to(Path(tempfile.gettempdir()))
    original = s.group
    title = "Ледяная стрела и усиление стихий для прохождения кампании и первых карт"
    note = save_notes(title, "1–20\nПроверь лук.\n21–50\nДобавь поддержку.\nПроверь ману.", s.home / "guides")
    gap = save_notes("Путь мага", "1–35\nПервый набор.\n45–65\nСравни жезлы.", s.home / "guides")
    s.scan()
    w.change_guide(note)
    scale = s.data.get("hud_scale", "normal")
    s.data["hud_scale"] = "large"
    for mode, name in ((0, "route"), (1, "skills")):
        w.overlay.select(mode)
        capture(w.overlay, "guide-note-" + name)
        text = " ".join(q.text() for q in w.overlay.findChildren(QLabel) if q.isVisible())
        assert "Добавь поддержку" in text and "Добавь гайд" not in text
        label = next(q for q in w.overlay.findChildren(QLabel) if q.isVisible() and q.toolTip() == title)
        assert label.text().endswith("…") and label.accessibleName() == title
    s.data["hud_scale"] = scale
    w.change_stage(s.builds[0]["path"])
    w.overlay.select(1)
    capture(w.overlay, "guide-pin")
    auto = next(
        b
        for b in w.overlay.findChildren(QPushButton)
        if b.isVisible() and b.accessibleName() == "Вернуть автовыбор этапа"
    )
    auto.click()
    assert not s.fixed and s.stage["start"] == 21
    w.change_guide(gap)
    w.overlay.select(1)
    assert (
        s.stage_gap
        and s.transition[0] == 45
        and s.description == "Первый набор."
        and "Сравни жезлы" in j.upcoming(s)
    )
    for mode in (0, 1):
        w.overlay.select(mode)
        QApplication.processEvents()
        assert not any("Первый набор" in q.text() for q in w.overlay.findChildren(QLabel) if q.isVisible())
    capture(w.overlay, "guide-gap")
    capture(w, "guide-gap-screen")
    w.change_guide(original)
    assert s.group == original and not s.stage_gap
    selection_check(w, capture)


def selection_check(w, capture):
    """A confirmation after comparison must stay on the reviewed weapon set."""
    s = w.s
    assert w.testing and s.home.is_relative_to(Path(tempfile.gettempdir()))
    original = dict(s.sheet)
    w.inspect(BLADE.replace("Oak Edge", "Silver Edge"), True, True)
    assert s.set_sheet({"dex": 60, "str": 49, "weapon_set": 2})
    before = dict(s.items)
    w.inspect(NEW)
    assert s.slot == "Weapon2"
    capture(w.overlay, "set-confirm")
    assert any(q.isVisible() and q.text() == j.SLOTS[s.slot] for q in w.overlay.findChildren(QLabel))
    w.inspect(NEW, True)
    assert s.slot == "Weapon2" and s.items["Weapon2"]["name"] == "Dusk Sever"
    assert s.items["Weapon1"] == before["Weapon1"]
    capture(w.overlay, "set-receipt")
    w.undo_gear()
    assert s.items == before and not s.stale
    assert s.set_sheet(original)


def loot_batch_check(w, capture):
    """Exercise the packaged loot tab, with no clipboard, network or profile edits."""
    import loot_batch
    import loot_view

    stock = dict(w.s.items)
    w.inspect(NEW + "\n" + BLADE + "\n" + ring("Example", 85))
    assert w.page == loot_view.PAGE
    book = w.drops.book
    assert len(book.rows) == 3
    assert book.rows[0].item and book.rows[0].item["name"] == "Dusk Sever"
    assert book.rows[1].item and book.rows[1].item["name"] == "Oak Edge"
    capture(w, "batch")
    row = book.rows[2]
    row.offer = loot_batch.price_sample("5 8 40", "Exalted Orb", w.prices.league)
    w.drops.choose(row)
    assert "8 Exalted" in w.drops.plan(row).title
    capture(w, "batch-price")
    w.drops.discard()
    w.overlay.dismiss()
    assert w.s.items == stock


def rehearse(app, cls, planner, out):
    out.mkdir(exist_ok=True, parents=True)
    errors = []

    def capture(w, name):
        for _ in range(4):
            app.processEvents()
        assert w.grab().save(str(out / (name + ".png")))
        for q in w.findChildren(QLabel):
            if not q.isVisible() or q.wordWrap():
                continue
            needed, available = q.sizeHint().width(), q.width()
            if isinstance(q, ElidedLabel):
                # The layout reserves space for the full title if possible.
                # Check the actual text being painted, including the ellipsis.
                needed = q.fontMetrics().horizontalAdvance(q.text())
                available = q.contentsRect().width()
                assert q.text() and q.accessibleName() == q.full
            if available + 1 < needed:
                errors.append([name, q.text()[:28], needed, available])
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    with tempfile.TemporaryDirectory() as directory:
        synthetic = planner is None
        planner, log = fixture(Path(directory)) if synthetic else (planner, None)
        s = Session(directory, planner, log)
        w = cls(s, testing=True)
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        w.overlay.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        w.resize(1150, 865)
        w.show()
        for i, tab in enumerate(w.tabs):
            tab.click()
            assert w.page == i
            if i == 1:
                for _ in range(3):
                    app.processEvents()
            capture(w, "page" + str(i))
        w.pin_panel()
        for name in ["hud", "gems", "zone", "loot", "map"]:
            capture(w.overlay, name)
            w.overlay.cycle()
        w.go(0)
        w.resize(925, 635)
        capture(w, "small")
        w.resize(1150, 865)
        if not s.snap["character_confirmed"] and s.snap["name"]:
            w.confirm()
        if synthetic:
            loot_batch_check(w, capture)
        w.inspect(BLADE, True)
        assert s.items["Weapon1"]["stats"]["pdps"] == 56
        w.inspect(NEW)
        comparison = s.comparison()
        assert comparison and comparison["rows"]
        capture(w, "compare")
        capture(w.overlay, "item")
        w.equip()
        assert s.items["Weapon1"]["name"] == "Dusk Sever"
        w.undo_gear()
        assert s.items["Weapon1"]["name"] == "Oak Edge"
        if synthetic:
            ring_check(w, capture)
            login_check(w, capture)
            impact_check(w, capture)
            sync_check(w, capture)
        w.inspect("invalid")
        assert s.candidate is None
        if s.skills:
            w.go(2)
            key = j.gem_key(s.skills[0])
            w.mark(key, True)
            assert s.checks[key]
        if s.builds:
            w.change_stage(s.builds[-1]["path"])
            assert s.stage == s.builds[-1]
            w.change_stage("")
            assert s.stage == s.auto
        w.go(0)
        w.close()
        t = Session(directory, planner, log)
        assert t.items["Weapon1"]["name"] == "Oak Edge"
        assert t.checks == s.checks
        result = {
            "source": "fixture" if synthetic else "local",
            "stages": len(s.builds),
            "groups": len(s.groups),
            "level": s.level,
            "zone": s.snap["zone"],
            "total": len(s.known),
            "match": len(s.hit),
            "target": len(s.targets),
            "path": s.path_nodes,
            "quest": s.qkey,
            "alerts": errors,
            "verified": True,
        }
        (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        QApplication.windowIcon().pixmap(256, 256).save(str(out / "Waystone.ico"))
    return 0
