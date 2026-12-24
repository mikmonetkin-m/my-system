import json, subprocess, sys, tempfile, unittest
from pathlib import Path
FACT = Path('/root/Claude/agents/video/reels_factory')
sys.path.insert(0, str(FACT))
import hook_standard as s
import hook_queue as q
import generate_batch as g
import build_local as bl

ETALONS = [
    {
        "cluster": "Кластер 1",
        "cluster_name": "Своё дело / запасной вариант в интернете",
        "hook_screen": "Хочу своё дело в интернете, но не хочу становиться блогером. Есть формат вообще без съёмок и вложений.",
        "highlight": "становиться блогером",
        "cta_screen": "Как это устроено — в описании",
        "paragraphs": [
            "1. Вечером ловишь себя на мысли, что хочешь своё дело в интернете, но всё упирается в нежелание становиться блогером.",
            "2. Кажется, что без ежедневных сторис, камеры и больших вложений здесь вообще нечего начинать.",
            "3. Со всех сторон советуют либо открывать бизнес с риском, либо увольняться и жить в телефоне сутками.",
            "4. В итоге проходит ещё один месяц на одной зарплате, а запасного варианта так и не появляется.",
            "5. На деле есть формат без камеры и съёмок себя, без лишней публичности и стартовых вложений.",
            "Напиши «ПЕРВЫЙ» в комментариях — отправлю в личку готовую схему запасного варианта в интернете без блога."
        ]
    },
    {
        "cluster": "Кластер 2",
        "cluster_name": "Специалисты — приток клиентов и развитие без съёмок себя",
        "hook_screen": "После рабочего дня с клиентами сил снимать себя уже нет. Приток новых заказов спокойно работает без видео.",
        "highlight": "сил снимать себя",
        "cta_screen": "Как приходят заказы — в описании",
        "paragraphs": [
            "1. К концу дня после встреч и работы руками хочется просто отдохнуть, а не ставить камеру перед лицом.",
            "2. Кажется, что без регулярных разговорных видео и самопиара поток клиентов быстро встанет.",
            "3. Советы «снимай каждый свой шаг и записывай сторис после работы» только выжимают остатки сил.",
            "4. В итоге либо выгораешь от съёмок, либо откладываешь развитие дела на потом и зависишь от случайного сарафана.",
            "5. На практике короткие ролики без лица приводят новых клиентов и освобождают вечера от постоянных съёмок.",
            "Напиши «ПЕРВЫЙ» в комментариях — отправлю в личку готовую схему притока клиентов без съёмок себя."
        ]
    },
    {
        "cluster": "Кластер 3",
        "cluster_name": "Тематический блог без лица для развития и аудитории (без темы заработка)",
        "hook_screen": "Давно хочешь свой блог по теме, но смущают коллеги? Аудиторию набирают и вообще без лица.",
        "highlight": "смущают коллеги",
        "cta_screen": "Как вести блог — в описании",
        "paragraphs": [
            "1. В голове давно крутится интересная тема, которой хочется делиться и собирать вокруг неё близких по духу людей.",
            "2. Но каждый раз останавливает неловкость перед знакомыми, коллегами и страх лишних разговоров за спиной.",
            "3. Вокруг твердят, что любой блог строится только на личных историях, открытом лице и жизни напоказ.",
            "4. Из-за этого интересная тема так и остаётся только в голове, а своя аудитория не растёт.",
            "5. Тематический блог без лица даёт спокойно развиваться в любимой теме и собирать подписчиков без лишней публичности.",
            "Напиши «ПЕРВЫЙ» в комментариях — отправлю в личку готовую схему тематического блога без лица."
        ]
    },
    {
        "cluster": "Кластер 4",
        "cluster_name": "Блог без лица как мягкий старт и тренировочная площадка",
        "hook_screen": "Пока сомневаешься и не знаешь, что снимать на камеру? Формат без лица даёт опору до выхода в кадр.",
        "highlight": "даёт опору до выхода",
        "cta_screen": "С чего начать — в описании",
        "paragraphs": [
            "1. Хочется проявляться и развивать свой блог, но внутри нет опоры и совсем непонятно, что вообще снимать на камеру.",
            "2. Кажется, что перед объективом нужно сразу говорить уверенно и выглядеть как опытный ведущий.",
            "3. Советы «просто включи камеру и будь собой» только усиливают ступор и отбивают желание даже пробовать.",
            "4. В результате откладываешь месяц за месяцем и так и не проверяешь, какая тема откликнется людям.",
            "5. Блог без лица работает как спокойная тренировочная площадка: обкатываешь тему в текстах и естественно выходишь в кадр позже.",
            "Напиши «ПЕРВЫЙ» в комментариях — отправлю в личку готовую схему мягкого старта без камеры."
        ]
    }
]
BASE = ETALONS[0]

def item(et=BASE, **ov):
    row = {'mode': 'СМЫСЛЫ', 'cluster': et['cluster'], 'hook_screen': et['hook_screen'], 'highlight': et['highlight'], 'cta_screen': et['cta_screen']}
    row.update(ov)
    return row

def critic(total=10):
    return {**dict.fromkeys(('c1_clarity', 'c2_contrast', 'c3_open_loop', 'c4_kitchen_speech', 'c5_highlight_caption'), 2), 'total': total, 'case_ok': True, 'leak_ok': True, 'caption_no_steps_ok': True}

class StandardTests(unittest.TestCase):
    def test_master_and_4_etalons(self):
        self.assertEqual(g.load_skill_hook_rules(), s.load_master())
        stop_patterns, _ = g.load_stop_patterns()
        for et in ETALONS:
            row = item(et)
            self.assertTrue(14 <= len(row['hook_screen'].split()) <= 18, et['hook_screen'])
            self.assertEqual(s.validate_hook_fields(row), [], et['cluster'])
            self.assertEqual(g.validate_hook_item(row, stop_patterns, 'СМЫСЛЫ', from_approved=False), [], et['cluster'])
            self.assertEqual(g.validate_caption_item(et['paragraphs'], stop_patterns, 'СМЫСЛЫ', cluster=et['cluster']), [], et['cluster'])
            lines = bl.wrap_hook(et['hook_screen'], et['highlight'])
            self.assertTrue(2 <= len(lines) <= 5, (et['cluster'], len(lines), lines))

    def test_lengths_14_18(self):
        for count in (13, 14, 18, 19):
            words = ['Хочу', 'своё', 'дело', 'в', 'интернете,', 'но', 'без', 'блога.'] + ['Готовый'] * (count - 9) + ['вариант.']
            row = item(BASE, hook_screen=' '.join(words), highlight='дело в интернете')
            self.assertEqual(len(row['hook_screen'].split()), count)
            self.assertEqual(not s.validate_hook_fields(row), 14 <= count <= 18, count)
            self.assertEqual(not g.validate_hook_item(row, [], 'СМЫСЛЫ', from_approved=True), 14 <= count <= 18, count)

    def test_no_asterisks_no_two_questions_no_slang_no_preach_and_cluster3_pure(self):
        bad = [
            item(BASE, hook_screen='Хочу д*ход в интернете, но без блога. Есть формат вообще без съёмок и вложений.', highlight='д*ход в интернете'),
            item(BASE, hook_screen='Хочу своё дело в интернете, но страшно? Кто проверял вообще без опыта в сети?', highlight='страшно? Кто'),
            item(BASE, hook_screen='Хочу своё дело в интернете, но коплю сохранёнки. Есть формат вообще без съёмок и вложений.', highlight='коплю сохранёнки'),
            item(BASE, hook_screen='Перестань откладывать своё дело в интернете каждый вечер. Есть формат вообще без съёмок и вложений.', highlight='откладывать своё дело'),
            item(ETALONS[2], hook_screen='Хочется вести блог по интересной теме ради заработка без коллег. Развивать аудиторию можно без публичности.', highlight='ради заработка'),
            item(BASE, hook_screen='Хочу своё дело в интернете, но сниматься не хочу. Тихий формат без камеры работает каждый день.', highlight='Тихий формат без'),
            item(BASE, hook_screen='Хочу своё дело в интернете, но сниматься не хочу. Спокойный формат без камеры работает каждый день.', highlight='Спокойный формат без'),
            item(ETALONS[2], hook_screen='Давно хочешь блог, но смущают коллеги. В сети легко растят аудиторию без лица.', highlight='смущают коллеги'),
            item(ETALONS[2], hook_screen='Хочется свой блог без лица, но читателей сложно собрать. Аудитория приходит без камеры.', highlight='сложно собрать'),
            item(BASE, hook_screen='Хочу своё дело в интернете, но не хочу сниматься. Есть вариант вообще без блога и камер.', highlight='но не хочу'),
        ]
        for row in bad:
            self.assertTrue(s.validate_hook_fields(row), row['hook_screen'])

    def test_cluster3_caption_forbids_earnings(self):
        paras = list(ETALONS[2]['paragraphs'])
        paras[3] = '4. Иначе теряешь клиентов и запасной вариант заработка в интернете.'
        self.assertTrue(g.validate_caption_item(paras, [], 'СМЫСЛЫ', cluster='Кластер 3'))

    def test_start_word_rotation_max_2_of_10(self):
        rows = [item(BASE, hook_screen=f"Хочу своё дело в интернете, но барьер номер {i}. Есть понятный вариант вообще без съёмок.") for i in range(3)]
        self.assertIn(2, s.start_word_rotation_errors(rows))

    def test_cluster_distribution_15(self):
        assigned = [c for c, _ in g.assign_balanced_clusters(15)]
        counts = {c: assigned.count(c) for c, _ in g.CLUSTER_DEFS}
        for c, n in counts.items():
            self.assertTrue(3 <= n <= 4, counts)

    def test_caption_adapted_cta_and_no_steps(self):
        self.assertEqual(g.validate_caption_item(BASE['paragraphs'], [], 'СМЫСЛЫ', cluster='Кластер 1'), [])
        bad_cta = list(BASE['paragraphs']); bad_cta[5] = '1. Напиши ПЕРВЫЙ, пришлю гайд.'
        self.assertTrue(g.validate_caption_item(bad_cta, [], 'СМЫСЛЫ', cluster='Кластер 1'))
        bad_step = list(BASE['paragraphs']); bad_step[2] = '3. Выбери задачу и выкладывай в сеть.'
        self.assertTrue(g.validate_caption_item(bad_step, [], 'СМЫСЛЫ', cluster='Кластер 1'))

    def test_ready_batch_requires_critic_before_caption_writes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); batch = root / 'batch.json'; old = g.CAPTIONS_DIR; g.CAPTIONS_DIR = root / 'captions'
            try:
                row = {**item(BASE), 'id': 'sample', 'paragraphs': BASE['paragraphs']}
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
        for et in ETALONS:
            code += '\n{ const r=validateHookClient(' + ','.join(json.dumps(x, ensure_ascii=False) for x in (et['hook_screen'], et['highlight'], et['cta_screen'])) + '); if(!r.ok) throw Error("Etalon failed in UI: " + JSON.stringify(r)); }\n'
        result = subprocess.run(['node', '-e', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

if __name__ == '__main__':
    unittest.main(verbosity=2)
