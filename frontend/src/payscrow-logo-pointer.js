// Decorative pointer response; the button's hit area and wordmark do not move.
const allowPointerMotion = matchMedia('(any-hover: hover) and (any-pointer: fine) and (prefers-reduced-motion: no-preference)');
const root = document.documentElement;
const proximity = 72;
let active = null;
let point = null;
let frame = 0;

const stop = () => {
  if (frame) cancelAnimationFrame(frame);
  frame = 0;
  point = null;
  if (!active) return;
  active.style.removeProperty('--ps-logo-pose');
  active = null;
};
function render() {
  frame = 0;
  if (!point || !allowPointerMotion.matches || root.dataset.reducedMotion === 'true') return stop();
  const mark = document.querySelector('.app-header .brand-logo');
  const brand = mark?.closest('.brand');
  if (!brand || !mark) return stop();
  if (active && active !== mark) stop();
  brand.dataset.logoTracking = '';
  const [x,y] = point ?? [];
  if (x === undefined || y === undefined) return;
  const b = brand.getBoundingClientRect();
  const dx = Math.max(b.left-x, 0, x-b.right);
  const dy = Math.max(b.top-y, 0, y-b.bottom);
  const distance = Math.hypot(dx,dy);
  if (distance >= proximity) return stop();
  const m = mark.getBoundingClientRect();
  const clamp = value => Math.max(-1,Math.min(1,value));
  const strength = 1 - (distance/proximity) ** 2;
  const nx = clamp((x-(m.left+m.right)/2)/90)*strength;
  const ny = clamp((y-(m.top+m.bottom)/2)/72)*strength;
  const pose = `perspective(360px) translate(${(nx*3.5).toFixed(2)}px,${(ny*3.5).toFixed(2)}px) rotateX(${(-ny*17).toFixed(2)}deg) rotateY(${(nx*19).toFixed(2)}deg)`;
  mark.style.setProperty('--ps-logo-pose',pose);
  active = mark;
}
window.addEventListener('pointermove', event => {
  if (event.pointerType !== 'mouse' && event.pointerType !== 'pen') return stop();
  if (!allowPointerMotion.matches || root.dataset.reducedMotion === 'true') return stop();
  point = [event.clientX,event.clientY];
  if (!frame) frame = requestAnimationFrame(render);
}, { passive:true });
document.documentElement.addEventListener('pointerleave',stop,{passive:true});
window.addEventListener('blur',stop);
window.addEventListener('scroll',stop,{passive:true,capture:true});
allowPointerMotion.addEventListener('change',stop);
new MutationObserver(stop).observe(root,{attributes:true,attributeFilter:['data-reduced-motion']});
