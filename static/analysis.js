"use strict";
const activeFilters = {};
let activeFilterColumn = null;
let activeCompanyIndex = null;
let activeDetailTab = "profit";

function stockTable() { return document.getElementById("stockTable"); }
function stockRows() { const table=stockTable(); return table ? Array.from(table.tBodies[0].rows) : []; }
function columnConfig(index) { const header=stockTable()?.tHead.rows[0].cells[index]; return header ? {type:header.dataset.type,percent:header.dataset.percent==="true",label:header.querySelector(".sort-button").textContent.replace(/[\u2191\u2193\u2195]/g,"").trim()} : null; }
function parseCellNumber(value) {
    const text=String(value??"").replace(/[,$\s]/g,"").replace(/\u00d7$/,"");
    const match=text.match(/^([+-]?(?:\d+\.?\d*|\.\d+))([KMBT])?%?$/i);
    if (!match) return NaN;
    const multiplier={K:1e3,M:1e6,B:1e9,T:1e12};
    const result=Number(match[1])*(multiplier[(match[2]||"").toUpperCase()]||1);
    return Number.isFinite(result)?result:NaN;
}
function cellText(cell) { return cell ? String(cell.dataset.sortValue??cell.textContent).trim() : ""; }
function getCellValue(cell) { const text=cellText(cell); const number=parseCellNumber(text); return Number.isNaN(number)?text.toLowerCase():number; }
function sortTable(index) {
    const table=stockTable(); if (!table) return;
    const header=table.tHead.rows[0].cells[index]; const config=columnConfig(index);
    const direction=header.getAttribute("aria-sort")==="ascending"?-1:1;
    const rows=stockRows();
    rows.sort((a,b)=>{
        const left=cellText(a.cells[index]),right=cellText(b.cells[index]);
        if (config.type==="numeric") {
            const x=parseCellNumber(left),y=parseCellNumber(right);
            if (Number.isNaN(x)) return Number.isNaN(y)?0:1;
            if (Number.isNaN(y)) return -1;
            return (x-y)*direction;
        }
        return left.localeCompare(right,undefined,{numeric:true,sensitivity:"base"})*direction;
    });
    table.tBodies[0].append(...rows);
    Array.from(table.tHead.rows[0].cells).forEach(th=>th.setAttribute("aria-sort","none"));
    header.setAttribute("aria-sort",direction===1?"ascending":"descending");
    header.querySelector(".sort-mark").textContent=direction===1?"\u2191":"\u2193";
}
function toggleFinancialColumns(button) {
    const table=stockTable(); if(!table)return;
    const visible=table.classList.toggle("show-financial-columns");
    button.textContent=visible?"Hide detailed columns":"Show detailed columns";
    button.setAttribute("aria-pressed",String(visible));
}
function openCompany(index) {
    const template=document.getElementById("company-details-"+index);
    const panel=document.getElementById("companyPanel");
    if (!template||!panel) return;
    activeCompanyIndex=String(index);
    document.getElementById("companyPanelContent").replaceChildren(template.content.cloneNode(true));
    panel.hidden=false;document.getElementById("analysisLayout").classList.add("has-panel");
    stockRows().forEach(row=>{const selected=row.dataset.companyIndex===activeCompanyIndex;row.classList.toggle("selected",selected);row.querySelector(".company-select").setAttribute("aria-expanded",String(selected));});
    panel.querySelectorAll(".detail-tab").forEach(button=>{
        button.addEventListener("click",()=>selectDetailTab(button.dataset.tab));
        button.addEventListener("keydown",event=>{
            if (!["ArrowLeft","ArrowRight","Home","End"].includes(event.key))return;
            const buttons=Array.from(panel.querySelectorAll(".detail-tab"));let i=buttons.indexOf(button);
            i=event.key==="Home"?0:event.key==="End"?buttons.length-1:(i+(event.key==="ArrowRight"?1:-1)+buttons.length)%buttons.length;
            event.preventDefault();selectDetailTab(buttons[i].dataset.tab);buttons[i].focus();
        });
    });
    selectDetailTab(activeDetailTab);
}
function selectDetailTab(tab) {
    const panel=document.getElementById("companyPanel");if(!panel)return;
    if (!Array.from(panel.querySelectorAll(".detail-tab")).some(button=>button.dataset.tab===tab))tab="profit";
    activeDetailTab=tab;
    panel.querySelectorAll(".detail-tab").forEach(button=>{const selected=button.dataset.tab===tab;button.setAttribute("aria-selected",String(selected));button.tabIndex=selected?0:-1;});
    panel.querySelectorAll("[data-panel]").forEach(section=>section.hidden=section.dataset.panel!==tab);
    const selectedTab=Array.from(panel.querySelectorAll(".detail-tab")).find(button=>button.dataset.tab===tab);
    selectedTab?.scrollIntoView({block:"nearest",inline:"nearest"});
}
function closeCompanyPanel(restoreFocus=true) {
    const index=activeCompanyIndex;
    const panel=document.getElementById("companyPanel");if(!panel)return;
    panel.hidden=true;document.getElementById("analysisLayout").classList.remove("has-panel");
    stockRows().forEach(row=>{row.classList.remove("selected");row.querySelector(".company-select").setAttribute("aria-expanded","false");});
    activeCompanyIndex=null;
    if(restoreFocus&&index!==null)document.querySelector('tr[data-company-index="'+index+'"] .company-select')?.focus();
}
function applyFilters() {
    const rows=stockRows();
    rows.forEach(row=>{
        row.hidden=!Object.entries(activeFilters).every(([index,filter])=>{
            const text=cellText(row.cells[Number(index)]);
            if(filter.type==="text")return filter.values.some(value=>value.toLowerCase()===text.toLowerCase());
            const actual=parseCellNumber(text),expected=parseCellNumber(filter.value);
            if(Number.isNaN(actual)||Number.isNaN(expected))return false;
            return filter.comparator===">"?actual>expected:filter.comparator==="<"?actual<expected:filter.comparator===">="?actual>=expected:actual<=expected;
        });
    });
    const visible=rows.filter(row=>!row.hidden);
    const count=document.getElementById("resultCount");if(count)count.textContent=visible.length===rows.length?rows.length+" companies":visible.length+" of "+rows.length+" companies";
    const empty=document.getElementById("noResults");if(empty)empty.hidden=visible.length>0;
    if(activeCompanyIndex!==null&&!visible.some(row=>row.dataset.companyIndex===activeCompanyIndex)){
        if(visible.length)openCompany(visible[0].dataset.companyIndex);else closeCompanyPanel(false);
    }
    updateFilterIcons();
}
function getUniqueColumnValues(index) { return [...new Set(stockRows().map(row=>cellText(row.cells[index])))].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true})); }
function updateFilterIcons() { document.querySelectorAll(".filter-icon").forEach(button=>button.classList.toggle("active",Boolean(activeFilters[button.dataset.column]))); }
function clearFilter(index) { delete activeFilters[index];applyFilters(); }
function clearAllFilters() { Object.keys(activeFilters).forEach(key=>delete activeFilters[key]);applyFilters();hideFilterPopup(); }
function makeButton(text,callback) { const button=document.createElement("button");button.type="button";button.className="button small";button.textContent=text;button.onclick=callback;return button; }
function buildFilterPopup(index) {
    const popup=document.getElementById("filterPopup"),config=columnConfig(index);if(!popup||!config)return;
    popup.replaceChildren();
    const title=document.createElement("h3");title.textContent="Filter "+config.label;popup.append(title);
    if(config.type==="text") {
        const search=document.createElement("input");search.type="text";search.placeholder="Search values...";search.setAttribute("aria-label","Search filter values");
        const options=document.createElement("div");options.className="filter-options";options.id="filterOptionList";
        popup.append(search,options);
        function render(){
            options.replaceChildren();const selected=activeFilters[index]?.values??getUniqueColumnValues(index);
            const matches=getUniqueColumnValues(index).filter(value=>value.toLowerCase().includes(search.value.trim().toLowerCase()));
            if(!matches.length){const message=document.createElement("p");message.className="filter-message";message.textContent="No matching values";options.append(message);}
            matches.forEach(value=>{const button=document.createElement("button");button.type="button";button.className="filter-option";button.textContent=(selected.includes(value)?"\u2713 ":"")+value;button.setAttribute("aria-pressed",String(selected.includes(value)));button.onclick=()=>{const all=getUniqueColumnValues(index);const next=new Set(activeFilters[index]?.values??all);if(next.has(value))next.delete(value);else next.add(value);if(next.size===all.length)delete activeFilters[index];else activeFilters[index]={type:"text",values:[...next]};applyFilters();render();};options.append(button);});
        }
        search.oninput=render;render();
        const actions=document.createElement("div");actions.className="filter-actions";
        actions.append(makeButton("Select all",()=>{delete activeFilters[index];applyFilters();render();}),makeButton("Select none",()=>{activeFilters[index]={type:"text",values:[]};applyFilters();render();}),makeButton("Clear",()=>{clearFilter(index);render();}),makeButton("Done",()=>hideFilterPopup()));popup.append(actions);
    } else {
        const operator=document.createElement("select");operator.className="filter-operator";operator.setAttribute("aria-label","Comparison");
        [[">","Greater than"],["<","Less than"],[">=","Greater or equal"],["<=","Less or equal"]].forEach(([value,label])=>{const option=document.createElement("option");option.value=value;option.textContent=label;operator.append(option);});
        const input=document.createElement("input");input.type="text";input.className="filter-value";input.placeholder=config.percent?"Enter percentage":"Enter number, e.g. 1.5B";input.setAttribute("aria-label","Filter value");
        const current=activeFilters[index];if(current){operator.value=current.comparator;input.value=current.value;}
        input.oninput=()=>input.setCustomValidity("");
        const actions=document.createElement("div");actions.className="filter-actions";
        actions.append(makeButton("Apply",()=>{if(Number.isNaN(parseCellNumber(input.value))){input.setCustomValidity("Enter a valid number");input.reportValidity();return;}activeFilters[index]={type:"numeric",comparator:operator.value,value:input.value};applyFilters();hideFilterPopup();}),makeButton("Clear",()=>{clearFilter(index);hideFilterPopup();}));
        popup.append(operator,input,actions);
    }
}
function toggleFilter(event,index) {
    event.stopPropagation();const popup=document.getElementById("filterPopup");if(!popup)return;
    if(activeFilterColumn===index&&!popup.hidden){hideFilterPopup();return;}
    hideFilterPopup(false);activeFilterColumn=index;buildFilterPopup(index);popup.hidden=false;popup.setAttribute("aria-hidden","false");event.currentTarget.setAttribute("aria-expanded","true");
    const rect=event.currentTarget.getBoundingClientRect();const width=popup.offsetWidth,height=popup.offsetHeight;
    popup.style.left=Math.max(12,Math.min(rect.left,window.innerWidth-width-12))+"px";
    popup.style.top=Math.max(12,Math.min(rect.bottom+8,window.innerHeight-height-12))+"px";
    popup.querySelector("input,select,button")?.focus();
}
function hideFilterPopup(restoreFocus=false) {
    const popup=document.getElementById("filterPopup");const previous=activeFilterColumn;
    if(popup){popup.hidden=true;popup.setAttribute("aria-hidden","true");}
    document.querySelectorAll(".filter-icon").forEach(button=>button.setAttribute("aria-expanded","false"));activeFilterColumn=null;
    if(restoreFocus&&previous!==null)document.querySelector('.filter-icon[data-column="'+previous+'"]')?.focus();
}

// Search history stays in this browser; choosing a history item
// only fills the form and never starts financial or AI requests.
function normalizeTickerQuery(value) {
    if (typeof value !== "string") return "";
    return [...new Set(value.slice(0,4000).split(",").map(s=>s.trim().toUpperCase()).filter(Boolean))].join(", ");
}
function initializeTickerHistory() {
    const input=document.getElementById("tickers"),form=document.getElementById("analysisForm"),menu=document.getElementById("tickerHistoryList");
    if(!input||!form||!menu)return;
    const historyKey="financialAnalysis.recentTickerSearches";
    const read=key=>{try{return localStorage.getItem(key);}catch{return null;}};
    const write=(key,value)=>{try{localStorage.setItem(key,value);}catch{}};
    let history=[],active=-1;
    try{const saved=JSON.parse(read(historyKey)||"[]");if(Array.isArray(saved))history=[...new Set(saved.map(normalizeTickerQuery).filter(Boolean))].slice(0,10);}catch{}
    function hide(){menu.hidden=true;active=-1;input.setAttribute("aria-expanded","false");input.removeAttribute("aria-activedescendant");}
    function choose(query){input.value=query;hide();}
    function render(filter=""){
        menu.replaceChildren();active=-1;input.removeAttribute("aria-activedescendant");
        history.filter(query=>query.toLowerCase().includes(filter.trim().toLowerCase())).forEach((query,index)=>{
            const option=document.createElement("button");option.type="button";option.className="ticker-history-option";option.id="ticker-history-"+index;
            option.setAttribute("role","option");option.setAttribute("aria-selected","false");option.tabIndex=-1;option.textContent=query;
            option.addEventListener("pointerdown",event=>event.preventDefault());option.addEventListener("click",()=>choose(query));menu.append(option);
        });
        menu.hidden=!menu.children.length;input.setAttribute("aria-expanded",String(!menu.hidden));
    }
    function remember(query){if(query){history=[query,...history.filter(item=>item!==query)].slice(0,10);write(historyKey,JSON.stringify(history));}}
    input.value="";
    try{localStorage.removeItem("financialAnalysis.tickerDraft");}catch{}
    write(historyKey,JSON.stringify(history));hide();
    window.addEventListener("pageshow",event=>{if(event.persisted){input.value="";hide();}});
    input.addEventListener("focus",()=>render());
    input.addEventListener("input",()=>render(input.value));
    input.addEventListener("blur",hide);
    input.addEventListener("keydown",event=>{
        if(event.key==="Escape"&&!menu.hidden){event.preventDefault();event.stopPropagation();hide();return;}
        if(["ArrowDown","ArrowUp"].includes(event.key)){
            event.preventDefault();if(menu.hidden)render(input.value);const options=[...menu.children];if(!options.length)return;
            active=(active+(event.key==="ArrowDown"?1:active===-1?0:-1)+options.length)%options.length;
            options.forEach((option,index)=>option.setAttribute("aria-selected",String(index===active)));
            input.setAttribute("aria-activedescendant",options[active].id);options[active].scrollIntoView({block:"nearest"});
        }else if(event.key==="Enter"&&!menu.hidden&&active>=0){event.preventDefault();choose(menu.children[active].textContent);}
    });
    form.addEventListener("submit",()=>{input.value=normalizeTickerQuery(input.value);remember(input.value);hide();});
}

function toggleDarkMode() {
    const enabled=document.body.classList.toggle("dark-mode");
    try{localStorage.setItem("darkMode",enabled?"enabled":"disabled");}catch{}
    const button=document.getElementById("themeToggle");if(button){button.setAttribute("aria-pressed",String(enabled));button.textContent=enabled?"Light mode":"Dark mode";}
}
if(typeof document!=="undefined") {
    document.addEventListener("DOMContentLoaded",()=>{
        initializeTickerHistory();
        let dark=false;try{const stored=localStorage.getItem("darkMode");dark=stored?stored==="enabled":window.matchMedia("(prefers-color-scheme: dark)").matches;}catch{}
        document.body.classList.toggle("dark-mode",dark);
        const toggle=document.getElementById("themeToggle");if(toggle){toggle.setAttribute("aria-pressed",String(dark));toggle.textContent=dark?"Light mode":"Dark mode";}
        const first=stockRows()[0];if(first)openCompany(first.dataset.companyIndex);
    });
    document.addEventListener("click",event=>{const popup=document.getElementById("filterPopup");if(popup&&!event.composedPath().includes(popup)&&!event.target.closest(".filter-icon"))hideFilterPopup();});
    document.addEventListener("keydown",event=>{if(event.key!=="Escape")return;const popup=document.getElementById("filterPopup");if(popup&&!popup.hidden)hideFilterPopup(true);else if(activeCompanyIndex!==null)closeCompanyPanel();});
    window.addEventListener("resize",()=>hideFilterPopup());
}


// One wrapping tooltip serves both existing and newly selected company panels.
if(typeof document!=="undefined") document.addEventListener("DOMContentLoaded",()=>{
    const tooltip=document.createElement("div");
    tooltip.id="metricTooltip";tooltip.className="metric-tooltip";
    tooltip.setAttribute("role","tooltip");tooltip.hidden=true;
    document.body.appendChild(tooltip);
    let active=null,hideTimer=null;
    const cancelHide=()=>{clearTimeout(hideTimer);};
    function hide(){
        cancelHide();tooltip.hidden=true;
        if(active)active.removeAttribute("aria-describedby");
        active=null;
    }
    function show(trigger){
        cancelHide();
        if(active&&active!==trigger)active.removeAttribute("aria-describedby");
        active=trigger;tooltip.textContent=trigger.dataset.tooltip;
        trigger.setAttribute("aria-describedby",tooltip.id);tooltip.hidden=false;
        const rect=trigger.getBoundingClientRect(),width=tooltip.offsetWidth,height=tooltip.offsetHeight;
        const left=Math.max(12,Math.min(rect.left,window.innerWidth-width-12));
        const top=rect.bottom+8+height<=window.innerHeight-12?rect.bottom+8:Math.max(12,rect.top-height-8);
        tooltip.style.left=left+"px";tooltip.style.top=top+"px";
    }
    const laterHide=()=>{cancelHide();hideTimer=setTimeout(hide,160);};
    document.addEventListener("pointerover",event=>{
        if(tooltip.contains(event.target)){cancelHide();return;}
        const trigger=event.target.closest("[data-tooltip]");
        if(trigger)show(trigger);
    });
    document.addEventListener("pointerout",event=>{
        if(!active)return;
        const next=event.relatedTarget;
        if(next&&(active.contains(next)||tooltip.contains(next)))return;
        if(active.contains(event.target)||tooltip.contains(event.target))laterHide();
    });
    document.addEventListener("focusin",event=>{
        const trigger=event.target.closest("[data-tooltip]");
        if(trigger)show(trigger);else hide();
    });
    document.addEventListener("focusout",event=>{if(active?.contains(event.target))laterHide();});
    document.addEventListener("click",event=>{
        const trigger=event.target.closest("[data-tooltip]");
        if(trigger)show(trigger);else if(!tooltip.contains(event.target))hide();
    });
    // Dismiss the explanation first, without also closing company details.
    document.addEventListener("keydown",event=>{
        if(event.key==="Escape"&&!tooltip.hidden){hide();event.stopImmediatePropagation();}
    },true);
    document.addEventListener("scroll",event=>{if(event.target!==tooltip)hide();},true);
    window.addEventListener("resize",hide);
});


// A filing request happens only after an explicit click, never on row selection.
const filingRequests = new Set();
if (typeof document !== "undefined") document.addEventListener("click", async (event) => {
    const button = event.target.closest(".filing-refresh");
    if (!button) return;
    const section = button.closest("[data-filing-insights]");
    const ticker = section.dataset.filingTicker;
    if (filingRequests.has(ticker)) return;
    filingRequests.add(ticker);
    const token = document.querySelector("main[data-analysis-token]").dataset.analysisToken;
    const containers = () => {
        const nodes = [...document.querySelectorAll("[data-filing-insights]")];
        document.querySelectorAll("template[id^='company-details-']").forEach(t => nodes.push(...t.content.querySelectorAll("[data-filing-insights]")));
        return nodes.filter(n => n.dataset.filingTicker === ticker);
    };
    const setBusy = (busy, message) => containers().forEach(n => {
        n.querySelector(".filing-refresh").disabled = busy;
        if (message) n.querySelector(".filing-status").textContent = message;
    });
    setBusy(true, "Checking SEC and saved insights. A new interpretation can take a few minutes…");
    try {
        const response = await fetch("/filing-insights", {method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify({token, ticker})});
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "Unable to load filing insights.");
        containers().forEach(n => {
            const fragment = document.createElement("template");
            fragment.innerHTML = data.fragments[n.dataset.filingInsights];
            n.replaceWith(fragment.content.cloneNode(true));
        });
    } catch (error) {
        setBusy(false, error.message || "Unable to load filing insights. Saved results were kept.");
    } finally {
        filingRequests.delete(ticker);
        setBusy(false);
    }
});
