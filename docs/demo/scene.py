"""Demo GIF scene for the README (demo-gif skill pipeline). Records the live demo.

    python docs/demo/scene.py
    python ~/.claude/skills/demo-gif/scripts/compose.py docs/demo/build --out docs/demo.gif
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.expanduser("~/.claude/skills/demo-gif/scripts"))
from director import Director, run  # noqa: E402

URL = os.environ.get("DEMO_URL", "https://clinic-call-qa.vercel.app")


async def scene(d: Director):
    p = d.page
    await d.goto(URL, settle=1.5)
    await p.locator("#sample option").first.wait_for(state="attached")
    await d.caption("Pick a clinic call", step=1)
    await d.click(p.locator("#sample"))
    await p.select_option("#sample", label="Blood thinner advice before an injection")
    await d.hold(0.8)
    await d.caption("Analyze it", step=2)
    await d.click(p.get_by_role("button", name="Analyze call"))
    await d.fast(p.locator(".verdict-word").wait_for(timeout=180_000), label="Reviewing the call")
    await d.caption("Verdict, with the exact words as evidence", step=3)
    await d.hold(0.6)
    await d.focus(p.locator("#result .verdict"), zoom=1.35)
    await d.arrow(p.locator("mark").first, "Quote verified")
    await d.hold(1.8)
    await d.clear_arrow()
    await d.unfocus()
    await d.caption("Served by NVIDIA, with provider failover", step=4)
    await p.locator(".usage").scroll_into_view_if_needed()
    await d.spotlight(p.locator(".usage"))
    await d.hold(1.8)
    await d.clear_spotlight()


run(
    scene,
    out=str(Path(__file__).with_name("build")),
    title="Call QA Analyzer",
    subtitle="Clinic call reviews with verified evidence",
    url_label="clinic-call-qa.vercel.app",
)
