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


class PageSiblingTest(unittest.TestCase):
    def link(self, resolver, pages, shop=frozenset()):
        """pages: {page: {name: [item_id, ...]}}"""
        all_ids, page_ids = {}, {}
        for page, names in pages.items():
            for name, ids in names.items():
                all_ids[name] = sorted(set(all_ids.get(name, []) + ids))
                page_ids[page] = sorted(set(page_ids.get(page, []) + ids))
        resolver.link_page_siblings(all_ids, page_ids, set(shop))

    def sets(self, resolver, name):
        return [set(s) for s in resolver.find_all_minimum_clog_dependency_sets(name)]

    def test_state_without_a_recipe_needs_what_its_sibling_needs(self):
        resolver = make_resolver({"trident": 1, "fang": 2}, {"toxic trident": [["trident", "fang"]]})
        self.link(resolver, {"page": {"toxic trident": [10], "trident of the swamp": [11]}})
        self.assertEqual(self.sets(resolver, "trident of the swamp"), [{1, 2}])

    def test_any_one_sibling_is_enough(self):
        resolver = make_resolver({"full trident": 1, "uncharged trident": 2}, {})
        self.link(resolver, {"page": {"full trident": [1], "uncharged trident": [2], "trident": [10]}})
        self.assertEqual(self.sets(resolver, "trident"), [{1}, {2}])
        # Another state of a clog item, so a drop must not make it free
        self.assertIn("trident", resolver.clog_variant_names)

    def test_what_is_made_from_the_state_follows(self):
        resolver = make_resolver({"trident": 1}, {"trident (o)": [["charged trident", "kit"]]})
        self.assertEqual(self.sets(resolver, "trident (o)"), [])
        self.link(resolver, {"page": {"trident": [1], "charged trident": [10]}})
        self.assertEqual(self.sets(resolver, "trident (o)"), [{1}])

    def test_linking_one_page_can_restrict_items_on_another(self):
        # brew(2) is only restricted once linked, which restricts mix(2), whose
        # page has another state without a recipe
        resolver = make_resolver({"shard": 1}, {"brew(3)": [["shard"]], "mix(2)": [["brew(2)", "caviar"]]})
        self.link(resolver, {
            "ancient mix": {"mix(1)": [20], "mix(2)": [21]},
            "ancient brew": {"brew(2)": [10], "brew(3)": [11]},
        })
        self.assertEqual(self.sets(resolver, "mix(1)"), [{1}])

    def assert_not_linked(self, resolver, pages, name, shop=frozenset()):
        before = resolver.recipes_by_item.get(name)
        self.link(resolver, pages, shop)
        self.assertEqual(resolver.recipes_by_item.get(name), before)

    def test_clog_free_sibling_leaves_it_free(self):
        resolver = make_resolver({"gem": 1}, {"ring (e)": [["gem"]], "ring (i)": [["gold"]]})
        self.assert_not_linked(resolver, {"p": {"ring (e)": [10], "ring (i)": [11], "ring": [12]}}, "ring")

    def test_shop_item_is_left_free(self):
        resolver = make_resolver({"gem": 1}, {"ring (e)": [["gem"]]})
        self.assert_not_linked(resolver, {"p": {"ring (e)": [10], "ring": [12]}}, "ring", shop={"ring"})

    def test_existing_recipe_is_kept(self):
        resolver = make_resolver({"gem": 1}, {"ring (e)": [["gem"]], "ring": [["gem", "gold"]]})
        self.assert_not_linked(resolver, {"p": {"ring (e)": [10], "ring": [12]}}, "ring")

    def test_ingredient_of_its_sibling_is_left_free(self):
        resolver = make_resolver({"gem": 1}, {"ring (e)": [["ring", "gem"]]})
        self.assert_not_linked(resolver, {"p": {"ring (e)": [10], "ring": [12]}}, "ring")

    def test_unrelated_page_with_the_same_item_name_leaves_it_free(self):
        resolver = make_resolver({"rocky": 1}, {})
        self.assert_not_linked(resolver, {"rocky": {"rocky": [1], "red": [10]}, "red": {"red": [11]}}, "red")

    def test_second_name_for_the_same_item_is_not_linked(self):
        resolver = make_resolver({"axe": 1, "head": 2}, {"felling axe": [["axe"]]})
        self.assert_not_linked(
            resolver, {"p": {"felling axe": [10, 11], "2h axe": [10]}}, "2h axe")
        self.assert_not_linked(
            resolver, {"p": {"head": [2, 12], "head (clue)": [2]}}, "head (clue)")


if __name__ == "__main__":
    unittest.main()
