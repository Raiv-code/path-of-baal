"""Path of Exile 2 campaign route, version 1.0 (six acts).

Zone ids and levels are the ones the game writes to Client.txt. Objectives and
rewards are in our own words, checked against two 1.0 guides (see SOURCES).
A reward the guides disagree on, or that only one lists, has `unconfirmed` set.
"""
from __future__ import annotations

from dataclasses import dataclass

VERSION = "1.0"
SOURCES = (
    "https://gamertagmythras.com/blog/path-of-exile-2/path-of-exile-2-campaign-walkthrough",
    "https://metabot.gg/en/path-of-exile-2/leveling",
)
POINTS_NOTE = ("Guides differ on whether the passive points are ordinary or "
               "weapon set points.")


@dataclass(frozen=True)
class Reward:
    id: str              # stable: saved in guide_done
    text: str            # what you get
    how: str             # what to do
    choice: bool = False
    unconfirmed: str = ""


@dataclass(frozen=True)
class Zone:
    id: str
    name: str
    level: int
    act: int
    objective: str
    optional: bool = False
    town: bool = False
    rewards: tuple[Reward, ...] = ()
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Act:
    number: int
    title: str
    zones: tuple[Zone, ...]


_ONE = "Only one of the two 1.0 guides lists this."
_ASC = "Only one of the two 1.0 guides lists the point count."


def R(id, text, how, choice=False, unconfirmed=""):
    return Reward(id, text, how, choice, unconfirmed)


def _act(number, title, *rows):
    zones = []
    for id_, name, level, objective, *rest in rows:
        extra = dict(rest[0]) if rest else {}
        zones.append(Zone(id_, name, level, number, objective, **extra))
    return Act(number, title, tuple(zones))


def _r(*rewards, **kw):
    return {"rewards": tuple(rewards), **kw}


OPT = {"optional": True}
TOWN = {"town": True}

ACTS = (
    _act(1, "Act 1",
         ("G1_1", "The Riverbank", 1, "Beat the Bloated Miller and reach town"),
         ("G1_town", "Clearfell Encampment", 15, "Town", TOWN),
         ("G1_2", "Clearfell", 2, "Find the way to the Grelwood",
          _r(R("a1_beira", "+10% cold resistance", "Kill Beira"))),
         ("G1_3", "Mud Burrow", 3, "Kill the Devourer", OPT),
         ("G1_4", "The Grelwood", 4, "Find the Tree of Souls"),
         ("G1_5", "The Red Vale", 5, "Beat the Rust King"),
         ("G1_6", "The Grim Tangle", 6, "Go through to the cemetery"),
         ("G1_7", "Cemetery of the Eternals", 7,
          "Clear both tombs, then beat Lachlann"),
         ("G1_8", "Mausoleum of the Praetor", 8, "Beat Draven"),
         ("G1_9", "Tomb of the Consort", 8, "Beat Asinia"),
         ("G1_11", "Hunting Grounds", 10, "Find the way to the farmlands",
          _r(R("a1_crowbell", "+2 passive points", "Kill the Crowbell"))),
         ("G1_12", "Freythorn", 11, "Clear the ritual altars",
          _r(R("a1_king_in_mists", "+30 Spirit", "Kill the King in the Mists"),
             optional=True)),
         ("G1_13_1", "Ogham Farmlands", 12, "Find the way to the village",
          _r(R("a1_una_lute", "+2 passive points",
               "Find Una's lute and take it back to Una"))),
         ("G1_13_2", "Ogham Village", 13, "Beat the Executioner"),
         ("G1_14", "The Manor Ramparts", 14, "Reach the manor"),
         ("G1_15", "Ogham Manor", 15, "Act boss: Count Geonor",
          _r(R("a1_candlemass", "+20 maximum life", "Kill Candlemass"))),
         ),
    _act(2, "Act 2",
         ("G2_1", "Vastiri Outskirts", 16, "Beat Rathbreaker"),
         ("G2_town", "The Ardura Caravan", 32, "Town", TOWN),
         ("G2_10_1", "Mawdun Quarry", 17, "Find the mine"),
         ("G2_10_2", "Mawdun Mine", 18, "Beat Rudja"),
         ("G2_2", "Traitor's Passage", 19, "Beat Balbala"),
         ("G2_3", "The Halani Gates", 20, "Drive off Jamanra"),
         ("G2_13", "Trial of the Sekhemas", 22, "First ascendancy trial",
          _r(R("a2_ascendancy", "Ascendancy points 1-2", "Finish the trial",
               unconfirmed=_ASC),
             aliases=("Sanctum_1_Foyer_1",))),
         ("G2_4_1", "Keth", 21, "Find the way to the Lost City",
          _r(R("a2_kabala", "+2 passive points", "Kill Kabala"))),
         ("G2_4_2", "The Lost City", 22, "Go through to the shrines"),
         ("G2_4_3", "Buried Shrines", 23, "Beat Azarian"),
         ("G2_5_1", "Mastodon Badlands", 26, "Find the Bone Pits"),
         ("G2_5_2", "The Bone Pits", 27, "Beat Ekbab"),
         ("G2_6", "Valley of the Titans", 24, "Find the Titan Grotto",
          _r(R("a2_charm", "+1 charm slot, and 30% more charm charges gained or "
               "30% longer charm effect", "Place a relic on the altar",
               choice=True))),
         ("G2_7", "The Titan Grotto", 25, "Beat Zalmarath"),
         ("G2_8", "Deshar", 28, "Find the Path of Mourning",
          _r(R("a2_final_letter", "+2 passive points",
               "Find the Final Letter and take it to Shambrin"))),
         ("G2_9_1", "Path of Mourning", 29, "Go through to the spires"),
         ("G2_9_2", "The Spires of Deshar", 30, "Beat Tor Gul",
          _r(R("a2_garukhan", "+10% lightning resistance",
               "Use the Sisters of Garukhan shrine"))),
         ("G2_12", "Dreadnought", 31, "Act boss: Jamanra"),
         ),
    _act(3, "Act 3",
         ("G3_1", "Sandswept Marsh", 33, "Reach the Ziggurat Encampment"),
         ("G3_town", "Ziggurat Encampment", 44, "Town", TOWN),
         ("G3_3", "Jungle Ruins", 34, "Find the way to the barrens",
          _r(R("a3_silverfist", "+2 passive points", "Kill Mighty Silverfist"))),
         ("G3_4", "The Venom Crypts", 35, "Find the venom for Servi",
          _r(R("a3_venom", "25% stun threshold, 30% elemental ailment threshold, "
               "or 25% mana regeneration", "Take the venom to Servi and pick one",
               choice=True,
               unconfirmed="Sources disagree on whether the pick is permanent. "
                           "Choose as if it is."),
             optional=True)),
         ("G3_2_1", "Infested Barrens", 35, "Find the wetlands and the machinarium"),
         ("G3_5", "Chimeral Wetlands", 36, "Beat Xyclucian for the trial key"),
         ("G3_10", "The Trial of Chaos", 38, "Second ascendancy trial",
          _r(R("a3_ascendancy", "Ascendancy points 3-4", "Finish the trial",
               unconfirmed=_ASC),
             aliases=("G3_10_Airlock",))),
         ("G3_6_1", "Jiquani's Machinarium", 37, "Power the way to the sanctum",
          _r(R("a3_blackjaw", "+10% fire resistance", "Kill Blackjaw"))),
         ("G3_6_2", "Jiquani's Sanctum", 38, "Beat Zicoatl"),
         ("G3_2_2", "The Matlan Waterways", 39, "Drain the water"),
         ("G3_7", "The Azak Bog", 40, "Side zone",
          _r(R("a3_ignagduk", "+30 Spirit", "Kill Ignagduk"), optional=True)),
         ("G3_8", "The Drowned City", 40, "Find the vault and the apex"),
         ("G3_9", "The Molten Vault", 41, "Beat Mektul"),
         ("G3_11", "Apex of Filth", 41, "Beat the Queen of Filth"),
         ("G3_12", "Temple of Kopec", 42, "Beat Ketzuli"),
         ("G3_14", "Utzaal", 43, "Beat Viper Napuatzi"),
         ("G3_16", "Aggorat", 44, "Find the Black Chambers",
          _r(R("a3_sacrifice", "+2 passive points",
               "Offer the Sacrificial Heart at the altar"))),
         ("G3_17", "The Black Chambers", 45, "Act boss: Doryani"),
         ),
    _act(4, "Act 4",
         ("G4_town", "Kingsmarch", 53, "Town. The islands can be done in any order",
          TOWN),
         ("G4_1_1", "Isle of Kin", 47, "Beat the Blind Beast"),
         ("G4_1_2", "Volcanic Warrens", 48, "Beat Krutog",
          _r(R("a4_sulphite", "+10% lightning resistance",
               "Look for a Sulphite Potion",
               unconfirmed="Disputed. One guide mentions it but does not count it."))),
         ("G4_2_1", "Kedge Bay", 46, "Beat Captain Hartlin"),
         ("G4_2_2", "Journey's End", 47, "Finish the Dark Mists quest",
          _r(R("a4_omniphobia", "+2 passive points", "Kill Omniphobia"))),
         ("G4_3_1", "Whakapanu Island", 49, "Find the caverns",
          _r(R("a4_shark", "Kaom's Lesson or Rakiata's Lesson (defences)",
               "Kill the Great White One and take the fin to Kaimana",
               choice=True))),
         ("G4_3_2", "Singing Caverns", 50, "Beat Diamora"),
         ("G4_4_1", "Eye of Hinekora", 48, "Find the Halls of the Dead",
          _r(R("a4_navali", "+5% maximum mana",
               "Visit Navali's rest in the Silent Hall"))),
         ("G4_4_2", "Halls of the Dead", 49, "Pass all three tests",
          _r(R("a4_tawhoa", "+5 dexterity or +5% lightning resistance",
               "Pass Tawhoa's test", choice=True),
             R("a4_tasalio", "+5 intelligence or +5% cold resistance",
               "Pass Tasalio's test", choice=True),
             R("a4_ngamahu", "+5 strength or +5% fire resistance",
               "Pass Ngamahu's test", choice=True))),
         ("G4_4_3", "Trial of the Ancestors", 51, "Beat Yama the White",
          _r(R("a4_yama", "+2 passive points",
               "Beat Yama, then talk to Hinekora"))),
         ("G4_5_1", "Abandoned Prison", 50, "Find Solitary Confinement",
          _r(R("a4_justice", "30% life or 30% mana recovery from flasks",
               "Use the Goddess of Justice", choice=True))),
         ("G4_5_2", "Solitary Confinement", 51, "Beat the Prisoner"),
         ("G4_7", "Shrike Island", 51, "Beat the Scourge of the Skies"),
         ("G4_8a", "Arastas", 52, "Beat Torvian", {"aliases": ("G4_8b",)}),
         ("G4_10", "The Excavation", 52, "Beat Benedictus"),
         ("G4_11_1a", "Ngakanu", 53, "Go through to the Heart of the Tribe",
          {"aliases": ("G4_11_1b",)}),
         ("G4_11_2", "Heart of the Tribe", 53, "Act boss: Tavakai"),
         ),
    _act(5, "Act 5",
         ("G5_1", "Oriath Harbour", 54, "Beat Odyg"),
         ("G5_town", "The Hideaway", 60, "Town",
          _r(R("a5_fish", "+1 passive point", "Catch the fish",
               unconfirmed="Only one of the two 1.0 guides lists this, and it does "
                           "not say which Act 5 zone it is in."), town=True)),
         ("G5_2", "Slums of Theopolis", 54, "Beat Ursea"),
         ("G5_3_1", "The Cisterns", 55, "Side zone",
          _r(R("a5_cisterns", "+5% maximum life",
               "Clear the blocked waterwheel"), optional=True)),
         ("G5_5", "Plaza of Patrons", 55, "Beat the Profane Colossus"),
         ("G5_6", "The Grand Arena", 56, "Side zone",
          _r(R("a5_thrax", "+2 passive points", "Kill Thrax"), optional=True)),
         ("G5_7", "Eternal Pantheon", 56, "Beat Phanos"),
         ("G5_8_1", "The Hallowed Tombs", 56, "Beat Caelus"),
         ("G5_8_2", "Blighted Crypt", 58, "Side zone",
          _r(R("a5_gemcrust", "+40 Spirit",
               "Kill the Heart of the Blight and take the Gemcrust Skull"),
             optional=True)),
         ("G5_9", "Gardens of Cecilia", 57, "Go through to the estates"),
         ("G5_10", "Fallen Estates", 57, "Find the High Templar's estate"),
         ("G5_11", "Estate of the High Templar", 58, "Beat Siro",
          _r(R("a5_library", "+5% chaos resistance", "Read the book in the library",
               unconfirmed=_ONE))),
         ("G5_12", "The Undercroft", 58, "Go through to the cradle"),
         ("G5_4", "Den of Pleasure", 59, "Side zone",
          _r(R("a5_armando", "+2 passive points", "Kill Armando"), optional=True)),
         ("G5_13", "Cradle of the Nine", 59, "Beat Paulius"),
         ("G5_14", "The Procession Hall", 59, "Beat Nero"),
         ("G5_15", "Noble Terraces", 60, "Beat Magnus"),
         ("G5_16", "Square of the Saviour", 60, "Act boss: Lumerius"),
         ),
    _act(6, "Act 6",
         ("G6_town", "All That Remains", 64, "Town", TOWN),
         ("G6_1", "Corrupted Expanse", 61, "Hub for the four dreams"),
         ("G6_2", "Asala's Dream", 61, "Save Asala"),
         ("G6_3", "Doryani's Dream", 63, "Save Doryani"),
         ("G6_4", "Tavakai's Dream", 63, "Save Tavakai"),
         ("G6_5", "Oriana's Dream", 63, "Face Oriana",
          _r(R("a6_oriana", "+2 passive points", "Kill Oriana"))),
         ("G6_6_1", "Domain of the Beast", 64, "Reach the Nexus"),
         ("G6_6_2", "Nexus of Nightmare", 64, "Final boss: the Beast"),
         ("G_Endgame_Town", "The Ziggurat Refuge", 65, "Endgame town",
          _r(R("a6_beast", "+2 passive points",
               "Kill the Beast, then talk to Doryani here",
               unconfirmed="One guide gives the points for the kill, the other for "
                           "talking to Doryani afterwards."), town=True)),
         ),
)

ZONES = tuple(z for act in ACTS for z in act.zones)
ORDER = {z.id: i for i, z in enumerate(ZONES)}
REWARDS = tuple((z, r) for z in ZONES for r in z.rewards)
END = len(ZONES) - 1
_BY_ID = {i: z for z in ZONES for i in (z.id, *z.aliases)}
# Trials are replayed in the endgame under the same ids.
_REPLAYED = {"G2_13", "Sanctum_1_Foyer_1", "G3_10", "G3_10_Airlock"}


def zone_for(area_id: str, level: int, previous_act: int | None = None) -> Zone | None:
    """Campaign zone for a logged area, or None (hideouts, maps, league areas)."""
    zone = _BY_ID.get(area_id)
    if zone and area_id in _REPLAYED:
        if level > zone.level + 10 or previous_act not in (None, zone.act):
            return None
    return zone


def is_endgame(area_id: str) -> bool:
    return area_id == "G_Endgame_Town" or area_id.startswith("Map")


def missed_rewards(reached: int | None, done) -> list[tuple[Zone, Reward]]:
    """Unticked rewards in zones before route position `reached`."""
    if reached is None:
        return []
    return [(z, r) for z, r in REWARDS
            if r.id not in done and (ORDER[z.id] < reached or reached == END)]
