"""Generate offline help from the body of the GitHub guide."""
from pathlib import Path
import subprocess

docs = Path(__file__).resolve().parents[1] / 'docs'
text = (docs/'Guide.md').read_text(encoding='utf8')
body = text[text.index('## С чего начать'):text.index('[К содержанию](#содержание)')]
meta = '''---
title: "ThunderBird Media Manager"
subtitle: "Руководство пользователя · 1.0.4 · Windows x64"
lang: ru
---

'''
html = subprocess.check_output(['pandoc','-f','markdown-smart','-s','--toc','--toc-depth=2',
    '--embed-resources','-H','../tools/guide-style.html'],cwd=docs,input=(meta+body).encode()).decode()
link = '<p><a style="color:#8ee5ff" href="Guide.pdf">Открыть PDF для печати · 8 страниц</a></p>'
(docs/'Guide.html').write_text(html.replace('</header>',link+'\n</header>'),encoding='utf8')
