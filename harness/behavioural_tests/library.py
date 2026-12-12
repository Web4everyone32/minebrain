"""Reusable behavioural tests built from acceptance criteria."""

from __future__ import annotations

from .spec import BehaviourTest, Check, Observation


def biome_change_test(x: int, y: int, z: int, biome: str, *, baseline: str = "minecraft:plains",
                      marker_block: str = "minecraft:stone") -> BehaviourTest:
    """Spec section 13 reference test: change one position's biome, nothing else.

    Biomes are stored per 4x4x4 cell, so "the block's biome" really means its
    cell. The test therefore requires the target to change, the six
    neighbouring cells to keep the baseline biome, and the blocks around the
    target to stay as they were. Whether a block in the same cell changed too
    is recorded as an observation of how this version behaves.
    """
    cx, cy, cz = (x // 4) * 4, (y // 4) * 4, (z // 4) * 4
    lo = (cx - 8, cy - 8, cz - 8)
    hi = (cx + 11, cy + 11, cz + 11)
    neighbours = [(cx + dx, cy + dy, cz + dz) for dx, dy, dz in
                  ((4, 0, 0), (-4, 0, 0), (0, 4, 0), (0, -4, 0), (0, 0, 4), (0, 0, -4))]
    around = [(x + dx, y, z + dz) for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1))]
    setup = [
        f"fill {lo[0]} {lo[1]} {lo[2]} {hi[0]} {hi[1]} {hi[2]} minecraft:air",
        f"fillbiome {lo[0]} {lo[1]} {lo[2]} {hi[0]} {hi[1]} {hi[2]} {baseline}",
        *(f"setblock {a} {b} {c} {marker_block}" for a, b, c in around),
    ]
    before = [Check(f"if biome {x} {y} {z} {baseline}", True, "target starts in the baseline biome")]
    before += [Check(f"if biome {a} {b} {c} {baseline}", True, "neighbour cell starts in baseline")
               for a, b, c in neighbours]
    after = [Check(f"if biome {x} {y} {z} {biome}", True, "target position has the requested biome")]
    after += [Check(f"if biome {a} {b} {c} {baseline}", True, f"neighbour cell {a},{b},{c} unchanged")
              for a, b, c in neighbours]
    after += [Check(f"if block {a} {b} {c} {marker_block}", True, f"block at {a},{b},{c} unchanged")
              for a, b, c in around]
    after += [Check(f"if block {x} {y} {z} minecraft:air", True, "target block itself unchanged")]
    same_cell = (cx + (1 if x % 4 != 1 else 2), y, z)
    observe = [Observation(f"if biome {same_cell[0]} {same_cell[1]} {same_cell[2]} {biome}",
                           "another position in the target's 4x4x4 biome cell also reads as the requested biome")]
    return BehaviourTest(
        name=f"biome_change_{x}_{y}_{z}",
        requirement=f"Change the biome at {x} {y} {z} to {biome} without changing surrounding blocks",
        setup=setup, before=before, after=after, observe=observe,
    )


def block_placed_test(x: int, y: int, z: int, block: str) -> BehaviourTest:
    return BehaviourTest(
        name=f"block_placed_{x}_{y}_{z}",
        requirement=f"Place {block} at {x} {y} {z}",
        setup=[f"setblock {x} {y} {z} minecraft:air"],
        before=[Check(f"if block {x} {y} {z} minecraft:air", True, "position starts empty")],
        after=[Check(f"if block {x} {y} {z} {block}", True, "block was placed")],
    )


def entity_count_test(selector: str, *, present: bool, setup: list[str] | None = None,
                      name: str = "entity_presence") -> BehaviourTest:
    return BehaviourTest(
        name=name, requirement=f"{'Some' if present else 'No'} entity matches {selector}",
        setup=setup or [],
        after=[Check(f"if entity {selector}", present, "entity presence after the commands")],
    )


def score_test(holder: str, objective: str, value_range: str, *, setup: list[str] | None = None) -> BehaviourTest:
    return BehaviourTest(
        name=f"score_{objective}", requirement=f"{holder} has {objective} in {value_range}",
        setup=setup or [],
        after=[Check(f"if score {holder} {objective} matches {value_range}", True, "score in range")],
    )
