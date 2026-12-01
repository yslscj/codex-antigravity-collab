import importlib.util,json,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('ag_bridge',Path(__file__).resolve().parents[1]/'server/antigravity_bridge.py')
ag=importlib.util.module_from_spec(spec);spec.loader.exec_module(ag)

class Tests(unittest.TestCase):
    def test_async_tool_does_not_hide_completed_visible_reply(self):
        with tempfile.TemporaryDirectory() as temp:
            ag.APP=Path(temp)
            p=ag.APP/'brain/session/.system_generated/logs/transcript.jsonl'
            p.parent.mkdir(parents=True)
            rows=[{'step_index':1,'type':'GENERIC','status':'RUNNING','content':'hidden tool'},
                {'step_index':2,'type':'PLANNER_RESPONSE','status':'DONE','content':'visible reply'},
                {'step_index':3,'type':'PLANNER_RESPONSE','status':'RUNNING','content':'incomplete must not show'},
                {'step_index':4,'type':'PLANNER_RESPONSE','status':'DONE','content':'later'}]
            p.write_text(''.join(json.dumps(r)+'\n' for r in rows),encoding='utf-8')
            result=ag.read('session',0)
            self.assertEqual(result['cursor'],2)
            self.assertEqual(result['messages'],[{'index':2,'role':'assistant','text':'visible reply'}])

if __name__=='__main__': unittest.main()
