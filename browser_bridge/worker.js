// A toolbar gesture grants one tab. A second click resumes a paused session.
let port, tabId, origin, paused = false;
function pause() {
  paused = true;
  chrome.action.setBadgeText({text:"II"});
}
chrome.tabs.onActivated.addListener(t => { if (port && t.tabId !== tabId) pause(); });
chrome.windows.onFocusChanged.addListener(async id => {
  if (port && !(await chrome.tabs.query({active:true, windowId:id}).catch(()=>[])).some(t=>t.id===tabId)) pause();
});
chrome.runtime.onMessage.addListener((msg, sender) => {
  if (sender.tab?.id === tabId && msg === "manual") pause();
});
chrome.tabs.onRemoved.addListener(id => { if (id === tabId) port?.disconnect(); });

async function command(req) {
  if (paused) throw Error("Manual control. Click FRIDAY in the toolbar to resume.");
  const tab = await chrome.tabs.get(tabId);
  if (!tab.active || !tab.url || new URL(tab.url).origin !== origin ||
      !(await chrome.windows.get(tab.windowId)).focused) {
    pause();
    throw Error("Tab or origin changed. Grant access again.");
  }
  if (paused || tab.id!==tabId) throw Error("Manual control.");
  const [{result}] = await chrome.scripting.executeScript({
    target:{tabId}, func:interact, args:[req]
  });
  if (!result) throw Error("No page response.");
  return result;
}
async function grant(tab) {
  if (!tab?.url || !/^https?:/.test(tab.url)) return;
  if(port && !paused && tabId===tab.id) {
    port.disconnect(); port=null; tabId=null;
    chrome.action.setBadgeText({text:""});
    return;
  }
  tabId = tab.id;
  origin = new URL(tab.url).origin;
  paused = false;
  chrome.action.setBadgeText({text:"ON"});
  chrome.action.setTitle({title:"FRIDAY Tab Control is active"});
  if (!port) {
    const p = port = chrome.runtime.connectNative("local.friday.tab");
    p.onDisconnect.addListener(() => {
      const error = chrome.runtime.lastError?.message;
      if (port !== p) return;
      port = null;
      paused = true;
      chrome.action.setBadgeText({text:"!"});
      chrome.action.setTitle({title: error ? "FRIDAY bridge disconnected: " + error :
        "FRIDAY bridge disconnected. Click to reconnect."});
    });
    p.onMessage.addListener(async req=>{
      try {p.postMessage(await command(req));}
      catch(e){p.postMessage("Error: "+e.message);}
    });
  }
  try {
    await command({op:"resume"});
  } catch (error) {
    if (port) pause();
    console.warn("FRIDAY grant:", error.message);
  }
}
chrome.action.onClicked.addListener(grant);

function interact({op, target, value, file, url, observed}) {
  if (op === "resume") globalThis.fridayPaused = false;
  if (!globalThis.fridayWatch) {
    globalThis.fridayWatch = true;
    for (const event of ["keydown","pointerdown","wheel","touchstart"]) {
      addEventListener(event, e=>{
        if(e.isTrusted) {globalThis.fridayPaused=true; chrome.runtime.sendMessage("manual");}
      },true);
    }
  }
  if(globalThis.fridayPaused) return "Error: Manual control.";
  if (op === "content_read" || op === "content_next") {
    const noise = 'nav,aside,footer,[role=navigation],[role=banner],[role=complementary],'
      + '[role=dialog],script,style,template,iframe,form,button,[hidden],[inert],[aria-hidden=true],'
      + '[class*="cookie" i],[class*="advert" i],[class*="related-post" i],[class*="newsletter" i],'
      + '[class~="ad"],[class~="ads"],[id^="google_ads"],[data-ad-slot],[class*="paywall" i]';
    const extract = (doc, base, whole) => {
      const candidates = [...doc.querySelectorAll('article,[itemprop=articleBody],[role=main],main')];
      const weight = el => [...el.querySelectorAll('p,pre,blockquote,li')]
        .filter(n => !n.closest(noise)).reduce((n,p)=>n+p.textContent.trim().length,0);
      const ranked = candidates.sort((a,b) => {
        const score = el => weight(el) * (el.matches('article,[itemprop=articleBody]') ? 1.4 : 1);
        return score(b) - score(a);
      });
      const root = ranked[0] || (whole ? null : doc.body);
      if (!root) return {text:"",article:false,partial:true};
      let blocks = [...root.querySelectorAll('h1,h2,h3,h4,p,li,pre,blockquote,figcaption,tr,[role=heading]')];
      if (!blocks.length && !whole) blocks = [root];
      const seen = new Set();
      const lines = [];
      for (const node of blocks) {
        if (node.closest(noise)) continue;
        if (!whole && ![...node.getClientRects()].some(r => r.bottom > 0 && r.top < innerHeight &&
          r.right > 0 && r.left < innerWidth)) continue;
        if (doc === document && getComputedStyle(node).visibility !== "visible") continue;
        const copy = node.cloneNode(true);
        copy.querySelectorAll(noise).forEach(el=>el.remove());
        const text = copy.textContent.replace(/\s+/g," ").trim();
        if (text && !seen.has(text)) {seen.add(text); lines.push(text);}
      }
      const text = lines.join("\n");
      const heading = root.querySelector('h1')?.textContent.trim() || doc.title.trim();
      const readableArticle = root.matches('article,[itemprop=articleBody]') ||
        Boolean(root.querySelector('h1') && root.querySelectorAll('p').length >= 3);
      let next = "";
      const link = root.querySelector('a[rel~=next]') ||
        (readableArticle && doc.querySelector('head link[rel~=next]'));
      if (whole && link?.getAttribute('href')) {
        const dest = new URL(link.getAttribute('href'),base);
        if (dest.origin === location.origin && /^https?:$/.test(dest.protocol) &&
          !dest.username && !dest.password && dest.href !== base) next = dest.href;
      }
      const gated = root.querySelector('[class*="paywall" i], [data-paywall], [aria-busy=true]') ||
        [...root.querySelectorAll('button,a')].some(el => /^(load more|continue reading|read more)$/i.test(el.textContent.trim()));
      return {text:heading && !text.startsWith(heading) && whole ? heading + "\n" + text.slice(0,100000) : text.slice(0,100000),
        article:readableArticle, partial:text.length > 100000 || Boolean(gated) || Boolean(whole && link && !next), next};
    };
    if (op === "content_read") {
      const layers = [...document.querySelectorAll('.pdfViewer .textLayer, .react-pdf__Page__textContent')];
      const visibleArea = el => {
        const r = el.getBoundingClientRect();
        return Math.max(0, Math.min(innerWidth,r.right)-Math.max(0,r.left)) *
          Math.max(0,Math.min(innerHeight,r.bottom)-Math.max(0,r.top));
      };
      if (layers.length || document.contentType === "application/pdf" ||
          document.querySelector('embed[type="application/pdf"]')) {
        const layer = layers.sort((a,b)=>visibleArea(b)-visibleArea(a))[0];
        if (!layer || !visibleArea(layer)) return JSON.stringify({text:"",article:false,pdf:true});
        const words = [...layer.querySelectorAll('span')]
          .filter(el => !el.querySelector('span') && visibleArea(el))
          .map(el => ({box:el.getBoundingClientRect(), text:el.textContent.trim()}))
          .filter(word => word.text)
          .sort((a,b)=>a.box.top-b.box.top || a.box.left-b.box.left);
        const lines = [];
        for (const word of words) {
          const line = lines.at(-1);
          if (line && Math.abs(line.top-word.box.top) <= 4) line.words.push(word);
          else lines.push({top:word.box.top,words:[word]});
        }
        const text = lines.map(line=>line.words.sort((a,b)=>a.box.left-b.box.left)
          .map(word=>word.text).join(" ")).join("\n");
        return JSON.stringify({text,article:false,pdf:true});
      }
      const result = extract(document, location.href, value === "whole");
      globalThis.fridayArticle = {page:location.href, next:result.next};
      return JSON.stringify(result);
    }
    if (!globalThis.fridayArticle?.next || globalThis.fridayArticle.page !== location.href ||
        url !== globalThis.fridayArticle.next) return "Error: Article page changed.";
    return fetch(url, {redirect:"error", signal:AbortSignal.timeout(2500)})
      .then(async response => {
        if (!response.ok || !response.headers.get("content-type")?.includes("text/html")) return "Error: Article unavailable.";
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let html = "";
        while (true) {
          const {done,value} = await reader.read();
          if (done) break;
          html += decoder.decode(value,{stream:true});
          if (html.length > 2_000_000) { await reader.cancel(); return "Error: Article is too large."; }
        }
        const doc = new DOMParser().parseFromString(html + decoder.decode(),"text/html");
        const result = extract(doc,url,true);
        globalThis.fridayArticle.next = result.next;
        return JSON.stringify(result);
      }).catch(()=>"Error: Article page unavailable.");
  }
  if (op.startsWith("shop_")) {
    if (location.origin !== "https://robu.in" && location.origin !== "https://www.robu.in")
      return "Error: This cart workflow needs the Robu tab.";
    if (/just a moment|attention required/i.test(document.title) ||
        document.querySelector("#challenge-form, #cf-challenge-running, .cf-turnstile iframe"))
      return "Error: Complete the site's browser check.";
    const productPath = /^\/product\/[a-z0-9-]+\/?$/i;
    const pathOf = href => {
      try {
        const link = new URL(href, location.href);
        return link.origin === location.origin && productPath.test(link.pathname) ?
          link.pathname.replace(/\/$/, "") + "/" : "";
      } catch { return ""; }
    };
    const go = destination => {
      setTimeout(() => location.assign(destination), 80);
      return JSON.stringify({navigating:true});
    };
    if (op === "shop_search") {
      if (typeof value !== "string" || value.length < 3 || value.length > 100)
        return "Error: Invalid product search.";
      return go("/?" + new URLSearchParams({s:value, post_type:"product"}));
    }
    if (op === "shop_product") {
      if (typeof target !== "string" || !productPath.test(target))
        return "Error: Invalid product page.";
      return go(target);
    }
    if (op === "shop_cart") return go("/cart/");
    const button = document.querySelector("form.cart button.single_add_to_cart_button");
    const product = document.querySelector("h1.product_title, main h1, h1");
    const canAdd = button && !button.disabled && !button.classList.contains("disabled") &&
      button.getClientRects().length && /add to cart/i.test(button.innerText);
    if (op === "shop_add") {
      if (!canAdd || !productPath.test(location.pathname) || pathOf(target) !== pathOf(location.href) ||
          /out of stock/i.test(document.querySelector(".stock")?.innerText || ""))
        return "Error: The exact product cannot be added.";
      const form = button.form;
      const submit = new URL(button.getAttribute("formaction") || form.action || location.href);
      if (submit.origin !== location.origin || submit.pathname !== location.pathname)
        return "Error: Unexpected product form destination.";
      const quantity = Number(value);
      const field = form.querySelector("input.qty");
      if (!Number.isInteger(quantity) || quantity < 1 || quantity > 10 ||
          (field && field.max && quantity > Number(field.max)) || (!field && quantity !== 1))
        return "Error: The requested quantity is unavailable.";
      if (field) {
        field.value = String(quantity);
        field.dispatchEvent(new Event("change", {bubbles:true}));
      }
      button.click();
      return JSON.stringify({clicked:true});
    }
    if (op !== "shop_read") return "Error: Invalid cart operation.";
    const items = new Map();
    for (const link of document.querySelectorAll("li.product a[href], .products a[href], h2 a[href], h3 a[href]")) {
      const path = pathOf(link.href);
      const label = link.innerText.trim() || link.querySelector("img")?.alt || "";
      if (path && label.length > 4 && !items.has(path)) items.set(path, label.slice(0,180));
      if (items.size >= 12) break;
    }
    const rows = [...document.querySelectorAll(".woocommerce-cart-form__cart-item, .wc-block-cart-items__row")]
      .map(row => ({
        path:pathOf(row.querySelector(".product-name a, a.wc-block-components-product-name")?.href),
        name:row.querySelector(".product-name a, a.wc-block-components-product-name")?.innerText.trim().slice(0,180),
        quantity:Number(row.querySelector("input.qty, input.wc-block-components-quantity-selector__input")?.value)
      })).filter(row => row.path && row.quantity > 0);
    const total = document.querySelector(".order-total .amount, .wc-block-components-totals-footer-item .wc-block-components-totals-item__value");
    return JSON.stringify({
      path:location.pathname, search:new URLSearchParams(location.search).get("s"),
      name:product?.innerText.trim().slice(0,180), canAdd:Boolean(canAdd),
      stock:document.querySelector(".stock")?.innerText.trim().slice(0,100),
      notice:document.querySelector(".woocommerce-message, .woocommerce-error")?.innerText.trim().slice(0,200),
      products:[...items].map(([path,name]) => ({path,name})), rows,
      total:total?.innerText.trim().slice(0,50),
      empty:Boolean(document.querySelector(".cart-empty, .wc-block-cart__empty-cart__title")),
    });
  }
  const previous = globalThis.fridayView;
  if (observed && (previous?.id !== observed || previous.href !== location.href))
    return "Error: Page changed. Read the current tab again.";
  const inViewport = rect => rect.bottom > 0 && rect.right > 0 &&
    rect.top < innerHeight && rect.left < innerWidth;
  const main = document.querySelector('main,[role=main]') || document.body;
  const scrollable = () => {
    const nodes = [main, ...main.querySelectorAll('*')].slice(0, 2500).filter(e =>
      e.clientHeight > 120 && e.scrollHeight > e.clientHeight + 8 &&
      inViewport(e.getBoundingClientRect()) &&
      ["auto", "scroll"].includes(getComputedStyle(e).overflowY)
    );
    return [document.scrollingElement, ...nodes].filter(Boolean);
  };
  if (op==="scroll") {
    const direction = Math.sign(Number(value));
    if (!direction) return "Error: Give a scroll direction of 1 or -1.";
    const nodes = scrollable();
    const visible = nodes.filter(node => direction < 0 ? node.scrollTop > 0 :
      node.scrollTop + node.clientHeight + 4 < node.scrollHeight);
    // Prefer content panes when the document itself does not move.
    const node = visible[0];
    if (!node) return "The page didn't move.";
    const before = node.scrollTop;
    node.scrollBy({top: direction * node.clientHeight * .8, behavior:"instant"});
    return Math.abs(node.scrollTop - before) > 1 ? "Scrolled" : "The page didn't move.";
  }
  const controls = [...document.querySelectorAll('a[href],button,input,select,textarea,[role=button],[role=tab],[role=dialog],[contenteditable=true]')]
    .filter(e=>e.getClientRects().length && getComputedStyle(e).visibility==="visible" &&
      !e.disabled && !e.closest('[inert],[aria-disabled=true]') &&
      !["password","hidden"].includes(e.type) && !/cc-|password|one-time-code/.test(e.autocomplete||""));
  const name = e => (e.getAttribute("aria-label") || e.labels?.[0]?.innerText || e.innerText ||
    e.placeholder || e.title || e.name || "").trim().replace(/\s+/g," ").slice(0,150);
  // Keep element identity in the extension's isolated world, never in the model prompt.
  const context = e => e.closest('tr,li,article,[role=row]')?.innerText?.trim().replace(/\s+/g," ").slice(0,100) || "";
  const identity = e => JSON.stringify([name(e), context(e), e.type, e.href, e.formAction, e.form?.action]);
  if(op==="read" || op==="resume" || op==="find") {
    const id = Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
    const query = op === "find" ? (target || "").trim().toLowerCase() : "";
    if (op === "find" && (!query || query.length > 100))
      return "Error: Give a short phrase to find in browser controls.";
    const terms = query.split(/\s+/);
    const rank = e => Number(inViewport(e.getBoundingClientRect())) * 2 + Number(main.contains(e));
    const ranked = controls.filter(e => name(e) && (!query || terms.every(term =>
      (name(e) + " " + context(e)).toLowerCase().includes(term))))
      .sort((a,b) => rank(b) - rank(a));
    const handles = new Map(ranked.slice(0, 100).map((node, index) => ["#" + (index + 1), node]));
    globalThis.fridayView = {id, href:location.href, handles,
      elements:new Map(controls.map(e=>[e,identity(e)]))};
    const text = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
    const chunks = [];
    let length = 0;
    const range = document.createRange();
    for (let scan=0, node; scan<4500 && length<3300 && (node=text.nextNode()); scan++) {
      const value = node.textContent.trim().replace(/\s+/g," ");
      if (!value || !node.parentElement ||
          node.parentElement.closest("script,style,template,[hidden],[inert]")) continue;
      range.selectNodeContents(node);
      if (inViewport(range.getBoundingClientRect()) &&
          getComputedStyle(node.parentElement).visibility==="visible") {
        chunks.push(value.slice(0, 350));
        length += value.length;
      }
    }
    const positions = scrollable().filter(e=>e.scrollHeight>e.clientHeight+8)
      .slice(0,5).map(e=>[Math.round(e.scrollTop),e.scrollHeight-e.clientHeight]);
    const detail = e => {
      if (e.localName==="select") {
        const options = [...e.options].filter(o=>!o.disabled && o.text && o.value).slice(0,10);
        const names = options.map(o=>o.text.trim().slice(0,45)).join(" | ");
        return "Options: " + names + (e.selectedOptions[0]?.text ? ". Selected: "+e.selectedOptions[0].text : "");
      }
      return context(e);
    };
    return JSON.stringify({
      id, origin:location.origin, path:location.pathname, title:document.title,
      controls:[...handles].map(([key,e])=>[e.type||e.role||e.localName,name(e),key,
        detail(e)]),
      text:chunks.join("\n").slice(0,3500),
      positions
    });
  }
  if(op==="navigate" && new URL(url).origin===location.origin){location.assign(url);return "Navigating";}
  const keyed = /^#\d+$/.test(target||"");
  const chosen = keyed && observed ? previous?.handles?.get(target) : null;
  if (chosen && !chosen.isConnected) return "Error: Control changed. Read the current tab again.";
  const matches = controls.filter(e=>keyed ? e===chosen : target && name(e).toLowerCase()===target.toLowerCase());
  if(matches.length!==1) return "Error: Copy the #number from the latest Controls list for the intended row, or use a unique exact label.";
  const el=matches[0];
  if (observed && previous.elements.get(el)!==identity(el))
    return "Error: Control changed. Read the current tab again.";
  el.scrollIntoView({block:"center",behavior:"instant"});
  const r=el.getBoundingClientRect();
  if(!el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))) return "Error: Control obscured.";
  if (op==="click" && el.localName==="select")
    return "Error: Use tab_action with op=select and the desired option text.";
  if(op==="click" && el.type!=="file"){el.click();return "Clicked "+target;}
  if(op==="upload" && el.type==="file" && file){
    const dt=new DataTransfer();
    dt.items.add(new File([Uint8Array.from(atob(file.data),c=>c.charCodeAt(0))],file.name));
    el.files=dt.files;
  } else if(op==="select" && el.localName==="select"){
    const matches=[...el.options].filter(o=>!o.disabled && (o.text.trim()===value || o.value===value));
    if(matches.length!==1) return "Error: Option unavailable or ambiguous. Read the available options.";
    el.selectedIndex=matches[0].index;
  } else if(op==="type" && !el.readOnly && (el.localName==="textarea" || ["text","search","email","url","tel","number"].includes(el.type))){
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el),"value").set.call(el,value);
  } else return "Error: Unsupported control.";
  for(const ev of ["input","change"]) el.dispatchEvent(new Event(ev,{bubbles:true}));
  return "Updated "+target;
}
