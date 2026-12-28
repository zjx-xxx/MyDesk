import runpy,os,tempfile,asyncio,tkinter as tk
from pathlib import Path
from server import Access, Desk, identity
from unittest.mock import Mock
from check_codex import fake_cli, history_fixture
import codex_history

async def smoke():
    with tempfile.TemporaryDirectory() as folder:
        access = Access(Path(folder)/'key')
        d=Desk(*identity(),access)
        d.inputs.apply = Mock()
        (Path(folder)/".git").mkdir()
        another = Path(folder)/"second"
        (another/".git").mkdir(parents=True)
        d.ai.enable(folder)
        d.ai.enable(another, writable=True)
        codex_history.reader = history_fixture(another)
        d.ai.argv = fake_cli
        root=tk.Tk()
        panel=runpy.run_path('panel.pyw')['Panel'](root,d)
        root.update()
        panel.manage_ai()
        root.update()
        assert panel.manager.winfo_viewable()
        panel.close_manager()
        panel.toggle()
        root.update()
        assert access.pair and panel.picture
        ready=asyncio.Event()
        def tick():
            panel.tick()
            ready.set()
        task=asyncio.create_task(d.run(tick))
        try:
            await asyncio.wait([task,asyncio.create_task(ready.wait())],return_when=asyncio.FIRST_COMPLETED)
            if not task.done():
                p=await asyncio.create_subprocess_exec('node','smoke.cjs',
                     env=dict(os.environ,DESK_URL=d.url,DESK_TEST=access.pair))
                assert await p.wait()==0
                print(d.inputs.apply.call_args_list)
                assert not panel.picture
                taps = [a.args[0] for a in d.inputs.apply.call_args_list if a.args[0]['op']=='click']
                assert len(taps)==5
                assert all(abs(t[k]-.25)<.01 for t in taps[1:] for k in ('x','y'))
                assert any(args.args[0].get('text') for args in d.inputs.apply.call_args_list)
                d.inputs.apply.reset_mock()
                panel.stop()
        finally:
            d.stop=True
            await task
            root.destroy()
asyncio.run(smoke())
