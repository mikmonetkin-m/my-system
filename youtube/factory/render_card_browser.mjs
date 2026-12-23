// Render the same card with Chromium already present in the Remotion environment.
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [chromePath, html, output, rawFrames, ffmpeg] = process.argv.slice(2);
const frames = Number(rawFrames);
const chrome = spawn(chromePath, [
  '--headless', '--no-sandbox', '--disable-dev-shm-usage', '--disable-background-networking',
  '--remote-debugging-pipe', '--user-data-dir=' + resolve('chrome-profile'), 'about:blank',
], {stdio:['ignore','ignore','inherit','pipe','pipe']});
const encoder = spawn(ffmpeg, [
  '-nostdin','-v','error','-y','-threads','3','-f','image2pipe','-r','30','-vcodec','mjpeg','-i','pipe:0',
  '-an','-filter_threads','3','-vf','scale=in_range=pc:out_range=tv,format=yuv420p',
  '-c:v','libx264','-threads','3','-pix_fmt','yuv420p','-color_range','tv',
  '-preset','veryfast','-movflags','+faststart',output,
], {stdio:['pipe','ignore','inherit']});
const encoded = once(encoder, 'exit');
const requests = new Map();
let counter = 0;
let sessionId;
let onLoad;
let buffered = '';
chrome.stdio[4].setEncoding('utf8');
chrome.stdio[4].on('data', data => {
  buffered += data;
  let delimiter;
  while ((delimiter = buffered.indexOf('\0')) >= 0) {
    const message = JSON.parse(buffered.slice(0, delimiter));
    buffered = buffered.slice(delimiter + 1);
    if (message.method === 'Page.loadEventFired') onLoad?.();
    const pending = requests.get(message.id);
    if (!pending) continue;
    requests.delete(message.id);
    if (message.error) pending.reject(new Error(message.error.message));
    else pending.resolve(message.result);
  }
});
chrome.on('exit', () => requests.forEach(({reject}) => reject(new Error('Chromium stopped'))));
const send = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++counter;
  requests.set(id, {resolve,reject});
  chrome.stdio[3].write(JSON.stringify({method,params,id,...(sessionId && {sessionId})}) + '\0');
});
function checkEvaluation(result) {
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
}
try {
  const {targetId} = await send('Target.createTarget', {url:'about:blank'});
  ({sessionId} = await send('Target.attachToTarget', {targetId,flatten:true}));
  await send('Emulation.setDeviceMetricsOverride', {width:1920,height:1080,deviceScaleFactor:1,mobile:false});
  await send('Page.enable');
  const loaded = new Promise(resolve => { onLoad = resolve; });
  await send('Page.navigate', {url:pathToFileURL(html).href});
  await loaded;
  checkEvaluation(await send('Runtime.evaluate', {expression:'document.fonts.ready.then(() => true)',awaitPromise:true}));
  for (let i=0; i<frames; i++) {
    checkEvaluation(await send('Runtime.evaluate', {
      expression:'window.seekCard(' + (i * 1000 / 30) + '); new Promise(requestAnimationFrame)',awaitPromise:true,
    }));
    const {data} = await send('Page.captureScreenshot', {format:'jpeg',quality:93,clip:{x:0,y:0,width:1920,height:1080,scale:1}});
    if (!encoder.stdin.write(Buffer.from(data,'base64'))) await once(encoder.stdin,'drain');
  }
  encoder.stdin.end();
  const [code] = await encoded;
  if (code !== 0) throw new Error('FFmpeg exited with ' + code);
} finally {
  chrome.kill('SIGTERM');
  if (encoder.exitCode === null) encoder.kill('SIGTERM');
}
