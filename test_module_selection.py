import unittest,itertools
from desktop_app import selected_modes
class Tests(unittest.TestCase):
 def test_all_combinations(self):
  for bits in itertools.product([False,True],repeat=3):
   selected=dict(zip(['eps','vcu','ipb'],bits));result=selected_modes(selected)
   self.assertEqual('legacy' in result,bits[0]);self.assertEqual('continuous' in result,bits[0])
   self.assertEqual('vcu' in result,bits[1]);self.assertEqual('ipb' in result,bits[2])
 def test_eps_modes(self):
  self.assertEqual(selected_modes({'eps':True},'连续跟随'),['continuous'])
  self.assertEqual(selected_modes({'eps':True},'原有动作（含雷达图）'),['legacy'])
if __name__=='__main__':unittest.main()
