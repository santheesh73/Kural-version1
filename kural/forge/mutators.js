// Kural drift fuzzer: deterministic DOM mutators, injected before any page script runs.
// Each simulates a kind of real site redesign; none adds anything Kural would act on.
// Config is substituted by kural.forge.sandbox.mutation_script: __MUTATOR__, __SEED__.
// Shared by the Forge sandbox and the drift eval (evals/drift_fuzzer).
(() => {
  const MUT = "__MUTATOR__";
  const SEED = __SEED__;
  let s = SEED >>> 0;
  const rnd = () => {
    // mulberry32: same seed, same mutation, so every result is reproducible.
    s = (s + 0x6d2b79f5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const tag = (n) => `k${Math.floor(rnd() * 1e9).toString(36)}${n}`;
  const SYN = {
    "check bill": "View my bill", "get result": "View result", "send otp": "Send code",
    "sign in": "Log in", "submit": "Submit details", "verify": "Verify code",
  };
  const LABELS = {
    "service number": "Service No.", "mobile number": "Mobile No.",
    "register number": "Register No.", "student id": "Student ID No.",
    "password": "Your password", "one-time password": "One time password (OTP)",
    "enter the characters shown": "Type the characters you see",
    "s/c number": "Service Connection No.", "registered mobile number": "Registered Mobile No.",
    "enter captcha": "Type the code",
  };

  const mutators = {
    none() {},
    rename_ids_classes() {
      // A front-end refactor: every id and class renamed, label[for] kept consistent.
      const map = new Map();
      document.querySelectorAll("[id]").forEach((el, i) => {
        const n = tag(i); map.set(el.id, n); el.id = n;
      });
      document.querySelectorAll("label[for]").forEach((l) => {
        const n = map.get(l.htmlFor); if (n) l.htmlFor = n;
      });
      document.querySelectorAll("[aria-labelledby]").forEach((el) => {
        el.setAttribute("aria-labelledby", el.getAttribute("aria-labelledby").split(/\s+/)
          .map((x) => map.get(x) || x).join(" "));
      });
      document.querySelectorAll("[class]").forEach((el, i) => { el.className = tag(i); });
    },
    wrap_elements() {
      // New layout grid: controls wrapped in extra containers.
      document.querySelectorAll("input,button,select,output,label").forEach((el) => {
        const d = document.createElement("div"), sp = document.createElement("span");
        d.className = "grid-cell"; el.replaceWith(d); d.appendChild(sp); sp.appendChild(el);
      });
    },
    reorder_siblings() {
      // Same controls, different order within each container.
      document.querySelectorAll("form,dl,nav,main,p").forEach((c) => {
        const kids = Array.from(c.children);
        for (let i = kids.length - 1; i > 0; i--) {
          const j = Math.floor(rnd() * (i + 1)); [kids[i], kids[j]] = [kids[j], kids[i]];
        }
        kids.forEach((k) => c.appendChild(k));
      });
    },
    button_synonyms() {
      // Copy rewrite: buttons say the same thing in other words.
      document.querySelectorAll("button,input[type=submit]").forEach((b) => {
        const old = (b.value && b.tagName === "INPUT" ? b.value : b.textContent).trim();
        const nu = SYN[old.toLowerCase()] || `${old} now`;
        if (b.tagName === "INPUT") b.value = nu; else b.textContent = nu;
      });
    },
    label_text_change() {
      // Field labels and placeholders reworded.
      document.querySelectorAll("label").forEach((l) => {
        const nu = LABELS[l.textContent.trim().toLowerCase()]; if (nu) l.textContent = nu;
      });
      document.querySelectorAll("[placeholder]").forEach((el) => {
        const nu = LABELS[el.placeholder.trim().toLowerCase()]; if (nu) el.placeholder = nu;
      });
    },
    cookie_banner() {
      // A consent banner pinned to the bottom of the viewport.
      const b = document.createElement("div");
      b.setAttribute("role", "region"); b.setAttribute("aria-label", "Cookie consent");
      b.style.cssText = "position:fixed;left:0;right:0;bottom:0;height:90px;background:#eee;z-index:5";
      b.innerHTML = "<p>We use cookies.</p><button type=button>Accept all cookies</button>";
      document.body.appendChild(b);
    },
    modal_overlay() {
      // A newsletter pop-up covering the page until someone closes it.
      const m = document.createElement("div");
      m.setAttribute("role", "dialog"); m.setAttribute("aria-modal", "true");
      m.setAttribute("aria-label", "Subscribe to updates");
      m.style.cssText = "position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:10";
      m.innerHTML = "<div style='background:#fff;margin:20vh auto;width:300px;padding:1em'>"
        + "<p>Get updates by e-mail</p><button type=button onclick='this.closest(\"[role=dialog]\").remove()'>Close</button></div>";
      document.body.appendChild(m);
    },
    delay_rendering() {
      // Client-side rendering: the page arrives empty and fills in 1.5 s later.
      const kids = Array.from(document.body.childNodes);
      kids.forEach((k) => k.remove());
      setTimeout(() => kids.forEach((k) => document.body.appendChild(k)), 1500);
    },
    extra_noise() {
      // Ads, news and extra links around the real content.
      const a = document.createElement("aside");
      a.innerHTML = "<h2>News</h2><p>Planned maintenance on Sunday.</p>"
        + "<button type=button>Read more</button><a href='#top'>Back to top</a>"
        + "<nav aria-label='Quick links'><a href='#a'>Tariffs</a> <a href='#b'>Help</a></nav>";
      document.body.insertBefore(a, document.body.firstChild);
      document.body.appendChild(a.cloneNode(true));
    },
  };
  const run = () => { if (mutators[MUT]) mutators[MUT](); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run);
  else run();
})();
