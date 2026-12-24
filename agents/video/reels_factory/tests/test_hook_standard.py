import json, subprocess, sys, tempfile, unittest
from pathlib import Path
FACT = Path('/root/Claude/agents/video/reels_factory')
sys.path.insert(0, str(FACT))
import hook_standard as s
import hook_queue as q
import generate_batch as g

FEW_SHOT_6 = [
    ('Хочу своё дело в интернете, но не хочу становиться блогером. Есть формат, где вообще не нужно вести соцсети и снимать себя.', 'становиться блогером'),
    ('Надоело зависеть от одной зарплаты, но открывать свой бизнес страшно и дорого? Есть способ собрать запасной вариант в интернете без вложений.', 'запасной вариант в интернете'),
    ('Хочешь работать на себя в интернете, но в голове ноль идей, с чего начать? Придумывать с нуля не нужно — можно пойти по готовой схеме.', 'можно пойти по готовой'),
    ('Думаешь, в интернете получается только у тех, кто каждый день снимает свою жизнь? Своё дело в сети спокойно работает вообще без камеры.', 'вообще без камеры'),
    ('Кажется, чтобы работать на себя в сети, надо сначала выучить новую профессию? На деле многие начинают с того, что уже умеют — покажу как.', 'что уже умеют'),
    ('Смотришь ролики про работу в интернете, но так ни на что и не решился? Есть вариант гораздо проще тех сложных схем, которые обычно советуют.', 'гораздо проще тех сложных'),
]
BASE_HOOK, BASE_HL = FEW_SHOT_6[0]

def item(text=BASE_HOOK, hl=BASE_HL):
    return {'mode': 'СМЫСЛЫ', 'hook_screen': text, 'highlight': hl, 'cta_screen': s.DEFAULT_CTA_SCREEN}

def critic(total=10):
    return {**dict.fromkeys(('c1_clarity', 'c2_contrast', 'c3_open_loop', 'c4_kitchen_speech', 'c5_highlight_caption'), 2), 'total': total, 'case_ok': True, 'leak_ok': True, 'caption_no_steps_ok': True}

PARAS = [
    '1. Надоело зависеть от одной зарплаты и каждый вечер искать рабочие варианты.',
    '2. Кажется, чтобы что-то поменять, нужно бросить всё и стать блогером.',
    '3. Сложные курсы только запутывают, а открывать классический бизнес дорого.',
    '4. Месяцы проходят в сомнениях, и всё остаётся по-прежнему.',
    '5. На деле запасной вариант в интернете спокойно работает без камеры и соцсетей.',
    s.RULES['caption_cta'],
]

class StandardTests(unittest.TestCase):
    def test_master_and_few_shot_6(self):
        self.assertEqual(g.load_skill_hook_rules(), s.load_master())
        for text, hl in FEW_SHOT_6:
            errs = s.validate_hook_fields(item(text, hl))
            self.assertEqual(errs, [], (text, errs))

    def test_lengths_and_approved_no_bypass(self):
        for count in (17, 18, 25, 26):
            words = ['Хочу', 'своё', 'дело', 'в', 'интернете,', 'но', 'нет', 'блога.'] + ['Просто'] * (count - 9) + ['работает.']
            row = item(' '.join(words), 'дело в интернете')
            self.assertEqual(len(row['hook_screen'].split()), count)
            errors = s.validate_hook_fields(row)
            self.assertEqual(not errors, 18 <= count <= 25, (count, errors))
            errs = g.validate_hook_item(row, [], 'СМЫСЛЫ', from_approved=True)
            self.assertEqual(not errs, 18 <= count <= 25, (count, errs))

    def test_cta_exact_reference(self):
        self.assertIsNone(s.validate_cta_screen(s.DEFAULT_CTA_SCREEN))
        for cta in ('Читай описание', 'В описании "ПЕРВЫЙ"', 'Раз два три четыре пять шесть в описании', 'В описании гайд'):
            self.assertTrue(s.validate_cta_screen(cta), cta)

    def test_no_asterisks_no_two_questions_no_slang_no_preach(self):
        bad_variants = [
            item(BASE_HOOK.replace('своё дело в интернете', 'д*ход в интернете'), 'д*ход в интернете'),
            item('Хочу своё дело в интернете, но страшно начать? А кто вообще проверял, получится ли без опыта в сети?', 'страшно начать'),
            item('Хочу своё дело в интернете, но собираю сохранёнки каждый день. Есть формат, где не нужно снимать себя и всё работает.', 'собираю сохранёнки'),
            item('Хочу своё дело в интернете, но думаю люди не запускаются сами. Есть формат, где вообще не нужно снимать себя каждый день.', 'люди не запускаются'),
            item('Перестань откладывать своё дело в интернете на потом каждый вечер. Есть формат, где вообще не нужно вести соцсети и снимать себя.', 'откладывать своё дело'),
        ]
        for row in bad_variants:
            self.assertTrue(s.validate_hook_fields(row), row['hook_screen'])

    def test_start_word_rotation_max_2_of_10(self):
        rows = [
            item(f"Хочу своё дело в интернете, но мешает сомнение номер {i}. Есть формат без съёмок и соцсетей на каждый день.", 'формат без съёмок')
            for i in range(3)
        ]
        errs = s.start_word_rotation_errors(rows)
        self.assertIn(2, errs)

    def test_forbidden_all_modes_and_captions(self):
        for word in ('сохранёнки', 'запускаются', 'прогрев', 'призвание', 'личный бренд', 'продукт', 'мини-продукта', 'файл', 'гайд', 'упаковка', 'ниша', 'экспертности', 'регалии', '.pdf', 'д*ньги'):
            paras = PARAS.copy()
            paras[1] += ' ' + word
            self.assertTrue(g.validate_caption_item(paras, [], 'СМЫСЛЫ'), word)

    def test_caption_exact_cta_and_no_steps(self):
        self.assertEqual(g.validate_caption_item(PARAS, [], 'СМЫСЛЫ'), [])
        paras = PARAS.copy(); paras[5] = 'Напиши ПЕРВЫЙ, пришлю план.'
        self.assertTrue(g.validate_caption_item(paras, [], 'СМЫСЛЫ'))
        paras = PARAS.copy(); paras[2] = '3. Выбери задачу и выкладывай в сеть.'
        self.assertTrue(g.validate_caption_item(paras, [], 'СМЫСЛЫ'))

    def test_import_rejects_bad_and_cloned_starts(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)
            legacy = item(); legacy['id'] = 1
            (path / 'approved_hooks_legacy.json').write_text(json.dumps([legacy]))
            self.assertEqual(q.import_candidates(path, [item()]), [])
            h2 = item(FEW_SHOT_6[1][0], FEW_SHOT_6[1][1])
            self.assertEqual(len(q.import_candidates(path, [h2])), 1)

    def test_critic_rejects_missing_low_fabricated_total(self):
        self.assertEqual(s.validate_critic(critic()), [])
        for report in (None, critic(8), {**critic(), 'total': 9}, {**critic(), 'c1_clarity': True}, {**critic(), 'leak_ok': False}, {**critic(), 'caption_no_steps_ok': False}):
            self.assertTrue(s.validate_critic(report), report)

    def test_ready_batch_requires_critic_before_caption_writes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); batch = root / 'batch.json'; old = g.CAPTIONS_DIR; g.CAPTIONS_DIR = root / 'captions'
            try:
                row = {**item(), 'id': 'sample', 'paragraphs': PARAS}
                batch.write_text(json.dumps({'mode': 'СМЫСЛЫ', 'reels': [row]}))
                with self.assertRaisesRegex(RuntimeError, 'Critic'):
                    g.load_and_validate_batch(batch, 'СМЫСЛЫ', [])
                self.assertFalse(g.CAPTIONS_DIR.exists())
                row['critic_breakdown'] = critic()
                batch.write_text(json.dumps({'mode': 'СМЫСЛЫ', 'reels': [row]}))
                self.assertEqual(len(g.load_and_validate_batch(batch, 'СМЫСЛЫ', [])['reels']), 1)
            finally:
                g.CAPTIONS_DIR = old

    def test_browser_parameters_from_api(self):
        text = Path('/opt/smagin-mini/index.html').read_text(encoding='utf-8')
        a = text.index('function splitWords(')
        b = text.index('function renderHookPreview(', a)
        code = 'const hooksData=' + json.dumps({'rules': s.RULES}, ensure_ascii=False) + ';\n' + text[a:b]
        for text_h, hl_h in FEW_SHOT_6:
            code += '\n{ const r=validateHookClient(' + ','.join(json.dumps(x, ensure_ascii=False) for x in (text_h, hl_h, s.DEFAULT_CTA_SCREEN)) + '); if(!r.ok) throw Error("Few-shot failed in UI: " + JSON.stringify(r)); }\n'
        code += '\n{ const badStar=validateHookClient(' + json.dumps(BASE_HOOK.replace('своё дело в интернете', 'д*ход в интернете'), ensure_ascii=False) + ',' + json.dumps(BASE_HL, ensure_ascii=False) + ',' + json.dumps(s.DEFAULT_CTA_SCREEN, ensure_ascii=False) + '); if(badStar.ok) throw Error("UI accepted asterisk"); }\n'
        result = subprocess.run(['node', '-e', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

if __name__ == '__main__':
    unittest.main(verbosity=2)
