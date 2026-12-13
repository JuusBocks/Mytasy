import unittest
from mytasy.lineup_optimizer import optimize

def player(id, eligible, points, current_slot='BENCH', **extra):
    return dict(id=id, eligible=eligible, points=points, current_slot=current_slot, **extra)

class OptimizeTest(unittest.TestCase):
    def test_multiple_util_slots_keep_locked_and_start_bench(self):
        p=[player(1,[11],40,11,locked=True),player(2,[11],30,11,locked=True),player(3,[11],0,11),player(4,[11],35,12)]
        result=optimize(p,[11,11,11])
        self.assertEqual(set(result['slots'].values()),{1,2,4})
    def test_position_rearrangement_beats_greedy_selection(self):
        p = [player(1, ['PG','G'], 40), player(2, ['PG'], 35), player(3, ['G'], 10)]
        self.assertEqual(optimize(p, ['PG','G'])['slots'], {'PG':2,'G':1})
    def test_locked_player_is_not_moved(self):
        p = [player(1, ['PG'], 1, 'PG', locked=True), player(2, ['PG'], 50)]
        self.assertEqual(optimize(p, ['PG'])['slots']['PG'], 1)
    def test_ir_player_and_locked_bench_are_not_activated(self):
        p = [player(1, ['G'], 50, 'IR', injured_reserve=True), player(2, ['G'], 40, locked=True), player(3, ['G'], 10)]
        self.assertEqual(optimize(p, ['G'])['slots']['G'], 3)
    def test_empty_slot_beats_negative_expected_points(self):
        self.assertIsNone(optimize([player(1, ['G'], -1)], ['G'])['slots']['G'])
    def test_duplicate_player_rejected(self):
        with self.assertRaises(ValueError): optimize([player(1,['G'],1),player(1,['G'],2)], ['G'])
    def test_equal_projections_preserve_current_lineup(self):
        p=[player(1,['PG','G'],0,'PG'),player(2,['PG','G'],0,'G'),player(3,['PG','G'],0)]
        self.assertEqual(optimize(p,['PG','G'])['slots'],{'PG':1,'G':2})

if __name__ == '__main__': unittest.main()
