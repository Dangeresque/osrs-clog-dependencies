import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import clog_dependency_builder as builder

SEED = 1
OTHER = 2


def make_resolver(clog, recipes, free_names=None, overrides=None):
    items = {item_id: builder.Item(item_id, name) for name, item_id in clog.items()}
    with mock.patch.object(builder, "load_manual_dependency_overrides", return_value=overrides or {}):
        resolver = builder.DependencyResolver(items, free_names=free_names)
    resolver.recipes_by_item.update(recipes)
    return resolver


class CycleTest(unittest.TestCase):
    def assert_needs(self, resolver, name, *dep_sets):
        self.assertEqual(
            resolver.find_all_minimum_clog_dependency_sets(name),
            [frozenset(s) for s in dep_sets],
        )

    def test_reverting_a_recolour_is_not_a_source(self):
        resolver = make_resolver({"seed": SEED}, {
            "helm": [["seed", "shard"], ["helm (red)", "plain dye"], ["helm (blue)", "plain dye"]],
            "helm (red)": [["helm", "red dye"], ["helm (blue)", "red dye"]],
            "helm (blue)": [["helm", "blue dye"], ["helm (red)", "blue dye"]],
        })
        for name in ("helm", "helm (red)", "helm (blue)"):
            self.assert_needs(resolver, name, {SEED})

    def test_the_best_recipe_is_never_the_loop(self):
        resolver = make_resolver({"seed": SEED}, {
            "helm": [["helm (red)", "plain dye"], ["seed", "shard"]],
            "helm (red)": [["helm", "red dye"]],
        })
        self.assertEqual(resolver.get_best_recipe_index("helm"), 1)

    def test_a_clog_free_way_in_frees_the_whole_cycle(self):
        resolver = make_resolver({"seed": SEED}, {
            "helm": [["seed"], ["helm (red)"]],
            "helm (red)": [["helm"], ["logs"]],
        })
        self.assert_needs(resolver, "helm")
        self.assert_needs(resolver, "helm (red)")

    def test_a_cheaper_way_in_through_the_cycle_wins(self):
        # Whichever of the two is looked at first must not change the answer
        recipes = {"x": [["a", "b", "c"], ["y"]], "y": [["x"], ["a"]]}
        for order in (("x", "y"), ("y", "x")):
            resolver = make_resolver({"a": 1, "b": 2, "c": 3}, {n: recipes[n] for n in order})
            self.assert_needs(resolver, "x", {1})
            self.assert_needs(resolver, "y", {1})

    def test_equal_alternatives_spread_around_the_cycle(self):
        resolver = make_resolver({"seed": SEED, "other": OTHER}, {
            "helm": [["seed"], ["helm (red)"]],
            "helm (red)": [["other"], ["helm"]],
        })
        for name in ("helm", "helm (red)"):
            self.assert_needs(resolver, name, {SEED}, {OTHER})

    def test_items_only_made_from_each_other_are_base_items(self):
        # Capes come from a shop and are then dyed back and forth. What is
        # crafted from them still has its own requirements.
        resolver = make_resolver({"seed": SEED}, {
            "red cape": [["blue cape", "red dye"]],
            "blue cape": [["red cape", "blue dye"]],
            "fancy cape": [["red cape", "seed"]],
            "plain cloak": [["seed"], ["blue cape"]],
        })
        self.assert_needs(resolver, "red cape")
        self.assert_needs(resolver, "blue cape")
        self.assert_needs(resolver, "fancy cape", {SEED})
        self.assert_needs(resolver, "plain cloak")

    def test_free_names_and_overrides_ground_a_cycle(self):
        recipes = {"helm": [["seed"], ["helm (red)"]], "helm (red)": [["helm"]]}
        self.assert_needs(
            make_resolver({"seed": SEED}, recipes, free_names={"helm (red)"}), "helm")
        self.assert_needs(
            make_resolver({"seed": SEED}, recipes, overrides={"helm (red)": [frozenset({OTHER})]}),
            "helm", {SEED}, {OTHER})

    def test_mirrored_variant_patterns_do_not_create_a_cycle(self):
        resolver = make_resolver({"seed": SEED}, {
            "blade": [["seed", "shard"]],
            "blade (inactive)": [["blade (c)"]],
            "blade (c)": [["blade", "shard"]],
        })
        ids = {"blade": [10], "blade (inactive)": [11]}
        resolver.build_variant_relationships({}, ids)
        self.assertEqual(resolver.recipes_by_item["blade"], [["seed", "shard"]])
        for name in ("blade", "blade (inactive)", "blade (c)"):
            self.assert_needs(resolver, name, {SEED})

    def test_a_clog_item_is_not_craftable_from_itself(self):
        # Changing the pet's form and back must not unlock the pet
        resolver = make_resolver({"pet": 1, "claw": 2, "skin": 3}, {
            "pet": [["pet (form)", "skin"]],
            "pet (form)": [["pet", "claw"]],
        })
        self.assertIsNone(builder.find_clog_crafting_recipes("pet", resolver))

    def test_tradeable_intermediate_found_from_anywhere_in_a_cycle(self):
        recipes = {
            "a": [["seed"], ["b"], ["sold part", "seed"]],
            "b": [["a"]],
            "sold part": [["seed"]],
        }
        for order in (("a", "b"), ("b", "a")):
            resolver = make_resolver({"seed": SEED}, recipes)
            for name in order:
                self.assertTrue(resolver.has_tradeable_clog_gated_intermediate(name, {"sold part"}))


if __name__ == "__main__":
    unittest.main()
