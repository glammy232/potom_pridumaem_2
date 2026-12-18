// An illustrative walk-through; this component never creates a deal or moves funds.
const chapters = [
  ["Договоритесь в чате","Обсудите условия сделки с продавцом. ИИ проанализирует переписку и выделит достигнутые договорённости.","Переписка участников","«Заберу ноутбук за 42 000 ₽. Оплата после получения»","Продавец согласен с предложенными условиями.","Стоимость сделки","42 000 ₽"],
  ["Уточните детали","ИИ определит, каких условий не хватает, и задаст уточняющие вопросы. Отвечайте своими словами.","ИИ-помощник","«До какого числа вы должны получить ноутбук?»","«До 20 декабря, 18:00 по Екатеринбургу».","Срок получения","20 декабря, 18:00"],
  ["Получите готовый договор","ИИ преобразует ваши договорённости в цифровой договор с конкретными сроками, обязательствами и правилами расчёта.","Цифровой договор","Оплата после получения","После подтверждения получения ноутбука деньги поступят продавцу. Если срок истечёт без подтверждения и спора, средства вернутся покупателю.","Сумма договора","42 000 ₽"],
  ["Убедитесь, что всё в порядке","Система проверит договор на противоречия и возможную блокировку средств. ИИ дополнительно проанализирует спорные ситуации.","Результаты проверки","Договор прошёл проверку","Условия согласованы. Сценарии выплаты и возврата проверены. Рисков бессрочной блокировки средств не обнаружено.","Статус","Готов к подписанию"],
  ["Подпишите договор","После подписания обеими сторонами система зарезервирует виртуальные средства покупателя до выполнения условий сделки.","Договор подписан обеими сторонами","42 000 ₽ в резерве","Продавец видит, что деньги зарезервированы, и может передать ноутбук покупателю.","Статус","Ожидание передачи"],
  ["Проверьте покупку","Получите ноутбук и убедитесь, что он соответствует договорённостям. Если всё в порядке, подтвердите получение. Если возникла проблема, откройте спор.","Подтверждение получения","«Ноутбук получил. Всё работает»","Покупатель проверил товар и подтвердил его получение.","Статус","Получение подтверждено"],
  ["Расчёт выполнен автоматически","Вы получили ноутбук, продавец получил деньги. Все действия участников и финансовые операции сохранены в истории сделки.","Сделка завершена","Продавец получил 42 000 ₽","Все обязательства выполнены. Система автоматически перечислила зарезервированные средства продавцу.","",""]
];
const allowMotion=()=>!matchMedia("(prefers-reduced-motion: reduce)").matches&&document.documentElement.dataset.reducedMotion!=="true";
const clamp=(value,min=0,max=1)=>Math.min(max,Math.max(min,value));
class PayScrowWelcome extends HTMLElement {
  connectedCallback(){
    if(this.children.length) return;
    this.innerHTML=`
     <section class="ps-welcome" aria-labelledby="ps-welcome-title">
      <header class="ps-welcome-intro">
       <div class="ps-intro-copy">
        <p class="ps-welcome-context">Учебный эмулятор цифрового рубля</p>
        <h1 id="ps-welcome-title">Оплата по правилам сделки.</h1>
        <p class="ps-intro-lead">Опишите договорённость своими словами. PayScrow превратит её в цифровой договор, а вы проверите, как он сработает на виртуальных деньгах.</p>
       </div>
       <p class="ps-scroll-cue"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M12 4v15m-5-5 5 5 5-5"/></svg>Листайте, чтобы увидеть сделку в действии</p>
      </header>
      <section class="ps-welcome-story" aria-labelledby="ps-story-title">
       <div class="ps-story-pin">
       <header class="ps-story-intro"><h2 id="ps-story-title" tabindex="-1">От слов до расчёта</h2></header>
       <div class="ps-welcome-explainer">
        <div class="ps-welcome-stage" aria-hidden="true">
         <div class="ps-stage-copy"><span>Цифровой договор</span></div>
         <div class="ps-stage-art">
          <div class="ps-stage-deck">
           <div class="ps-deck-back ps-deck-far"></div><div class="ps-deck-back ps-deck-near"></div>
           <div class="ps-stage-document">
            <p class="ps-document-status"></p><h3></h3><p class="ps-document-caption"></p>
            <div class="ps-document-total"><span></span><strong></strong></div>
            <div class="ps-document-branches" hidden>
             <span><small>Выплачено продавцу</small><b>42 000 ₽</b></span>
             <span><small>Остаток в резерве</small><b>0 ₽</b></span>
            </div>
           </div>
          </div>
         </div>
        </div>
        <ol class="ps-welcome-steps" aria-label="Этапы сделки">
         ${chapters.map(([title,detail],i)=>`<li data-chapter="${i}"><h3>${title}</h3><p>${detail}</p></li>`).join("")}
        </ol>
       </div>
       </div><div class="ps-story-track" aria-hidden="true"></div>
      </section>
      <div class="ps-welcome-end ps-entry-end"><h2>Теперь попробуйте сами</h2><p>Создайте сделку или откройте готовый пример в эмуляторе.</p><a class="ps-public-cta" href="#/register">Попробовать эмулятор</a></div>
     </section>`;
    const story=this.querySelector(".ps-welcome-story"), intro=this.querySelector(".ps-welcome-intro");
    const pin=story.querySelector(".ps-story-pin"), track=story.querySelector(".ps-story-track");
    const art=story.querySelector(".ps-stage-art"), card=art.querySelector(".ps-stage-document");
    const steps=[...story.querySelectorAll("[data-chapter]")];
    const fields=[".ps-document-status","h3",".ps-document-caption",".ps-document-total span",".ps-document-total strong"].map(s=>card.querySelector(s));
    const branches=card.querySelector(".ps-document-branches"), total=card.querySelector(".ps-document-total");
    let selected=-1, frame=0, inset=0, travel=1;
    this.controller=new AbortController();
    const options={passive:true,capture:true,signal:this.controller.signal};
    const show=index=>{
      if(index===selected) return;
      selected=index;
      fields.forEach((element,i)=>element.textContent=chapters[index][i+2]);
      art.dataset.stage=String(index);
      branches.hidden=index!==chapters.length-1;
      total.hidden=!branches.hidden;
      steps.forEach((element,i)=>{ if(i===index)element.setAttribute("aria-current","step");else element.removeAttribute("aria-current"); });
    };
    const sync=()=>{
      frame=0;
      const moving=allowMotion();
      const p=moving?clamp((inset-story.getBoundingClientRect().top)/travel):0;
      const frameNumber=p*chapters.length;
      const index=Math.min(chapters.length-1,Math.floor(frameNumber));
      const phase=frameNumber-index;
      show(index);
      const swing=Math.sin(p*Math.PI*5);
      art.style.setProperty("--ps-deck-yaw",(-14+p*22+swing*5).toFixed(2)+"deg");
      art.style.setProperty("--ps-deck-pitch",(9-p*7+Math.sin(p*Math.PI*3)*2).toFixed(2)+"deg");
      art.style.setProperty("--ps-layer-space",(8+(1-Math.cos(p*Math.PI*8))*4).toFixed(2)+"px");
      const fade=clamp(Math.min(phase,1-phase)/.13);
      const entrance=(index===0&&phase<.13)||(index===chapters.length-1&&phase>.87)?1:fade;
      art.style.setProperty("--ps-chapter-opacity",String(.55+entrance*.45));
      art.style.setProperty("--ps-chapter-lift",((1-entrance)*8).toFixed(2)+"px");
    };
    const schedule=()=>{if(!frame) frame=requestAnimationFrame(sync)};
    const arrange=()=>{
      const header=document.querySelector(".app-header");
      intro.style.setProperty("--ps-intro-top",Math.round(intro.getBoundingClientRect().top+window.scrollY)+"px");
      story.style.setProperty("--ps-nav-height",(header?.offsetHeight||72)+"px");
      inset=Number.parseFloat(getComputedStyle(pin).top)||0;
      travel=Math.max(1,track.offsetHeight);
      schedule();
    };
    window.addEventListener("scroll",schedule,options);
    window.addEventListener("resize",arrange,options);
    const resize=new ResizeObserver(arrange);
    const header=document.querySelector(".app-header");
    if(header)resize.observe(header);
    const prefs=new MutationObserver(arrange);
    prefs.observe(document.documentElement,{attributes:true,attributeFilter:["data-reduced-motion"]});
    matchMedia("(prefers-reduced-motion: reduce)").addEventListener("change",arrange,options);
    this.stopFrame=()=>{if(frame) cancelAnimationFrame(frame);resize.disconnect();prefs.disconnect();};
    arrange();
    show(0);
  }
  disconnectedCallback(){this.controller?.abort();this.stopFrame?.();this.replaceChildren();}
}
if(!customElements.get("payscrow-welcome")) customElements.define("payscrow-welcome",PayScrowWelcome);
