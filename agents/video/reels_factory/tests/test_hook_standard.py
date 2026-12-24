import copy,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
FACT=Path('/root/Claude/agents/video/reels_factory')
sys.path.insert(0,str(FACT))
import hook_standard as s
import hook_queue as q
import generate_batch as g

BASE_HOOK='В интернете ждёшь д*ньги и копишь сохранёнки каждый вечер. Но привычный совет только мешает тебе начать сегодня.'
def item(text=BASE_HOOK):
 return {'mode':'СМЫСЛЫ','hook_screen':text,'highlight':'копишь сохранёнки','cta_screen':s.DEFAULT_CTA_SCREEN}
def critic(total=10):
 return {**dict.fromkeys(('c1_clarity','c2_contrast','c3_open_loop','c4_kitchen_speech','c5_highlight_caption'),2),'total':total,'case_ok':True,'leak_ok':True,'caption_no_steps_ok':True}
PARAS=['1. Ты снова листаешь чужие посты вечером.','2. Сохранёнок уже много, а ясности всё меньше.','3. Чужие советы только запутывают.','4. Проходит ещё месяц в ожидании.','5. Для старта не нужна камера.',s.RULES['caption_cta']]

class StandardTests(unittest.TestCase):
 def test_master_and_mechanics(self):
  self.assertEqual(len(g.KSU_MECHANICS_14),14)
  self.assertEqual(g.load_skill_hook_rules(),s.load_master())
  self.assertFalse(s.validate_hook_fields(item()))
 def test_lengths_and_approved_no_bypass(self):
  for count in (15,16,25,26):
   words=['В','интернете','ждёшь','д*ньги','и','копишь','сохранёнки.','Но']+['снова']*(count-9)+['медлишь.']
   row=item(' '.join(words));self.assertEqual(len(row['hook_screen'].split()),count)
   errors=s.validate_hook_fields(row)
   self.assertEqual(not errors,16<=count<=25,(count,errors))
   errs=g.validate_hook_item(row,[],'СМЫСЛЫ',from_approved=True)
   self.assertEqual(not errs,16<=count<=25,(count,errs))
 def test_cta_exact_reference(self):
  self.assertIsNone(s.validate_cta_screen(s.DEFAULT_CTA_SCREEN))
  for cta in ('Читай описание','В описании "ПЕРВЫЙ"','Раз два три четыре пять шесть в описании','В описании гайд'):
   self.assertTrue(s.validate_cta_screen(cta),cta)
 def test_anchors_and_highlight(self):
  for change in ({'hook_screen':BASE_HOOK.replace('В интернете','В тишине')},{'hook_screen':BASE_HOOK.replace('д*ньги','деньги')},{'highlight':'первые оплаты в сети'}):
   self.assertTrue(s.validate_hook_fields({**item(),**change}))
 def test_forbidden_all_modes_and_captions(self):
  for word in ('продукт','мини-продукта','файлом','гайд','упаковка','ниша','экспертности','продажи','.pdf'):
   self.assertTrue(s.HOOK_FORBIDDEN_RE.search(word),word)
   paras=PARAS.copy();paras[1]+=' '+word
   self.assertTrue(g.validate_caption_item(paras,[],'ТЕХНИЧКА'),word)
 def test_caption_exact_cta_and_no_steps(self):
  self.assertEqual(g.validate_caption_item(PARAS,[],'СМЫСЛЫ'),[])
  paras=PARAS.copy();paras[5]='Напиши ПЕРВЫЙ, пришлю план.'
  self.assertTrue(g.validate_caption_item(paras,[],'СМЫСЛЫ'))
  paras=PARAS.copy();paras[2]='3. Выбери задачу и выкладывай в сеть.'
  self.assertTrue(g.validate_caption_item(paras,[],'СМЫСЛЫ'))
 def test_rotation_full_and_rolling(self):
  rows=[item(BASE_HOOK.replace('д*ньги',anchor)) for anchor in s.RULES['safe_money_anchors']]
  self.assertEqual(s.anchor_rotation_errors(rows),{})
  self.assertTrue(s.anchor_rotation_errors([item()]*3))
  self.assertTrue(s.anchor_rotation_errors([item()]*16))
 def test_import_legacy_rejected_and_no_invalid_queue_writes(self):
  with tempfile.TemporaryDirectory() as td:
   path=Path(td);legacy=item();legacy['id']=1
   (path/'approved_hooks_legacy.json').write_text(json.dumps([legacy]))
   self.assertEqual(q.import_candidates(path,[item()]),[])
   self.assertEqual(q.import_candidates(path,[item('Короткий старый хук.')]),[])
   new=item(BASE_HOOK.replace('каждый вечер','каждое утро'))
   self.assertEqual(len(q.import_candidates(path,[new])),1)
 def test_critic_rejects_missing_low_fabricated_total(self):
  self.assertEqual(s.validate_critic(critic()),[])
  for report in (None,critic(8),{**critic(),'total':9},{**critic(),'c1_clarity':True},{**critic(),'leak_ok':False},{**critic(),'caption_no_steps_ok':False}):
   self.assertTrue(s.validate_critic(report),report)
 def test_ready_batch_requires_critic_before_caption_writes(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);batch=root/'batch.json';old=g.CAPTIONS_DIR;g.CAPTIONS_DIR=root/'captions'
   try:
    row={**item(),'id':'sample','paragraphs':PARAS}
    batch.write_text(json.dumps({'mode':'СМЫСЛЫ','reels':[row]}))
    with self.assertRaisesRegex(RuntimeError,'Critic'):g.load_and_validate_batch(batch,'СМЫСЛЫ',[])
    self.assertFalse(g.CAPTIONS_DIR.exists())
    row['critic_breakdown']=critic();batch.write_text(json.dumps({'mode':'СМЫСЛЫ','reels':[row]}))
    self.assertEqual(len(g.load_and_validate_batch(batch,'СМЫСЛЫ',[])['reels']),1)
   finally:g.CAPTIONS_DIR=old
 def test_browser_parameters_from_api(self):
  text=Path('/opt/smagin-mini/index.html').read_text();a=text.index('function splitWords(');b=text.index('function renderHookPreview(',a)
  code='const hooksData='+json.dumps({'rules':s.RULES},ensure_ascii=False)+';\n'+text[a:b]
  code+='\nconst r=validateHookClient('+','.join(json.dumps(x,ensure_ascii=False) for x in (BASE_HOOK,'копишь сохранёнки',s.DEFAULT_CTA_SCREEN))+'); if(!r.ok) throw Error(JSON.stringify(r));\n'
  code+='hooksData.rules.hook_min_words=22; const x=validateHookClient('+','.join(json.dumps(x,ensure_ascii=False) for x in (BASE_HOOK,'копишь сохранёнки',s.DEFAULT_CTA_SCREEN))+'); if(x.ok) throw Error("Did not use master parameters");'
  result=subprocess.run(['node','-e',code],capture_output=True,text=True)
  self.assertEqual(result.returncode,0,result.stderr)

if __name__=='__main__':unittest.main(verbosity=2)
