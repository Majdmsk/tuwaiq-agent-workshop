import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion, MotionConfig } from "framer-motion";

// All the text on the page, in one place.
const t = {
  welcomeTo: "Welcome to",
  appName: "المستشار الأكاديمي",
  intro: "مستشارك الأكاديمي: يحسب وضعك في كل مادة، وكم تحتاج لتصل لتقديرك، وكم غيابًا بقي لك، ويجيب من لوائح الجامعة مع المصدر.. Answers come only from KFUPM documents, with sources.",
  placeholder: "اسأل عن موادك، درجاتك، غيابك، أو لوائح الجامعة......",
  sources: "Sources",
  send: "Send",
  error: "Error: ",
  searching: "Searching the documents",
  signInTitle: "سجّل دخولك",
  signInBody: "ادخل بحساب Google الجامعي تبعك. ما منحفظ كلمة السر: Google هو اللي بيتأكد منها، ونحن منحفظ علاماتك ومحادثاتك بس.",
  signInHint: (d) => `استعمل إيميلك الجامعي (@${d}).`,
  signInLoading: "عم يتحمّل زر Google…",
  signInFailed: "ما قدرنا نحمّل زر Google. تأكد من الإنترنت وحدّث الصفحة.",
  menu: "القائمة",
  newChat: "محادثة جديدة",
  chats: "محادثاتي",
  noChats: "لسا ما في محادثات. أول سؤال بتسأله بينحفظ هون.",
  scores: "درجاتي",
  scoresHint: "اكتب درجتك من 100. المستشار بيستعملها لما تسأله عن وضعك.",
  signOut: "تسجيل الخروج",
  deleteData: "احذف بياناتي",
  deleteConfirm: "رح ينمسح حسابك وكل علاماتك ومحادثاتك. متأكد؟",
  deleteYes: "إي، احذف كل شي",
  cancel: "إلغاء",
  deleteChat: "احذف المحادثة",
  saved: "انحفظ",
};

async function api(path, options = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

const SUGGESTIONS = [
  "I got 90 in Hw1, 80 in Q1 and 70 in the midterm of MATH101-01. What do I need to get a B+?",
  "غبت 7 مرات في MATH101-01، كم غياب باقي لي قبل الحرمان؟",
  "What do I have due soon in MATH101-01?",
  "أخذت 40 في Q1 بمادة MATH101-01، أقدر أعيد الكويز؟",
];

// One soft spring for everything, so all motion feels like the same family.
const spring = { type: "spring", stiffness: 320, damping: 30, mass: 0.8 };

export default function App() {
  const [auth, setAuth] = useState(null); // {sign_in, client_id, domain, user} from /api/me
  useEffect(() => {
    api("/api/me").then(setAuth).catch(() => setAuth({ sign_in: false, user: null }));
  }, []);
  if (!auth) return null;
  if (auth.sign_in && !auth.user) {
    return <SignIn auth={auth} onSignedIn={(user) => setAuth({ ...auth, user })} />;
  }
  return <Chat auth={auth} onSignedOut={() => setAuth({ ...auth, user: null })} />;
}

function Chat({ auth, onSignedOut }) {
  const signedIn = Boolean(auth.user);
  const [conversationId, setConversationId] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [menuOpen, setMenuOpen] = useState(false);
  const [messages, setMessages] = useState([]); // {id, role: "user"|"bot", text, sources, seconds, tools, error}
  const [history, setHistory] = useState([]); // the agent's memory, sent back with each question
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef(null);
  const inputRef = useRef(null);
  const chatting = messages.length > 0;

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  function loadConversations() {
    if (signedIn) api("/api/conversations").then((d) => setConversations(d.conversations)).catch(() => {});
  }
  useEffect(loadConversations, [signedIn]);

  function newChat() {
    setConversationId(null);
    setMessages([]);
    setHistory([]);
    setMenuOpen(false);
    inputRef.current?.focus();
  }

  async function openConversation(id) {
    try {
      const data = await api(`/api/conversations/${id}`);
      setConversationId(id);
      setHistory([]);
      setMessages(data.messages.map((m, i) => ({ id: `${id}-${i}`, role: m.role === "user" ? "user" : "bot", text: m.content })));
      setMenuOpen(false);
    } catch (e) {
      loadConversations();
    }
  }

  async function deleteConversation(id) {
    await api(`/api/conversations/${id}`, { method: "DELETE" }).catch(() => {});
    if (id === conversationId) newChat();
    loadConversations();
  }

  async function ask(question) {
    if (!question.trim() || busy) return;
    setInput("");
    setMessages((m) => [...m, { id: crypto.randomUUID(), role: "user", text: question }]);
    setBusy(true);
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, history, conversation_id: conversationId }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || res.statusText);
      setHistory(data.history);
      if (data.conversation_id && data.conversation_id !== conversationId) {
        setConversationId(data.conversation_id);
        loadConversations();
      }
      setMessages((m) => [...m, { id: crypto.randomUUID(), role: "bot", text: data.answer,
        sources: data.sources, seconds: data.seconds, tools: data.tools }]);
    } catch (e) {
      setMessages((m) => [...m, { id: crypto.randomUUID(), role: "bot", text: t.error + e.message, error: true }]);
    } finally {
      setBusy(false);
      inputRef.current?.focus();
    }
  }

  return (
    <MotionConfig reducedMotion="user">
      <div className="app">
        {/* Decorative stripes, like the KFUPM Student App. They step back once a conversation starts. */}
        <motion.div className="stripes stripes-top" animate={{ opacity: chatting ? 0.35 : 1 }} transition={{ duration: 0.6 }}>
          <Stripes seed={7} cols={20} color="var(--teal-light)" />
        </motion.div>
        <motion.div className="stripes stripes-bottom" animate={{ opacity: chatting ? 0.12 : 1 }} transition={{ duration: 0.6 }}>
          <Stripes seed={3} cols={22} color="var(--teal-dark)" delay={0.25} />
        </motion.div>

        <header>
          {signedIn && (
            <button className="menu-btn" onClick={() => setMenuOpen(true)} aria-label={t.menu} aria-expanded={menuOpen}>
              <span /><span /><span />
            </button>
          )}
          <AnimatePresence>
            {chatting && (
              <motion.span className="brand" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }} transition={spring}>
                {t.appName}
              </motion.span>
            )}
          </AnimatePresence>
        </header>

        <AnimatePresence>
          {menuOpen && (
            <Drawer
              key="drawer"
              user={auth.user}
              conversations={conversations}
              current={conversationId}
              onClose={() => setMenuOpen(false)}
              onNew={newChat}
              onOpen={openConversation}
              onDelete={deleteConversation}
              onSignedOut={onSignedOut}
            />
          )}
        </AnimatePresence>

        <main className="chat">
          <AnimatePresence mode="popLayout">
            {!chatting && <Welcome key="welcome" onPick={ask} />}
          </AnimatePresence>

          <AnimatePresence initial={false}>
            {messages.map((m) => <Message key={m.id} msg={m} />)}
            {busy && <Typing key="typing" label={t.searching} />}
          </AnimatePresence>
          <div ref={endRef} />
        </main>

        <motion.form
          className="composer"
          initial={{ y: 30, opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          transition={{ ...spring, delay: 0.2 }}
          onSubmit={(e) => { e.preventDefault(); ask(input); }}
        >
          <input
            ref={inputRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={t.placeholder}
            dir="auto"
            autoFocus
          />
          <motion.button
            type="submit"
            disabled={busy || !input.trim()}
            whileHover={{ y: -1 }}
            whileTap={{ scale: 0.95 }}
            transition={spring}
          >
            {t.send}
          </motion.button>
        </motion.form>
      </div>
    </MotionConfig>
  );
}

// Slanted bars in broken segments, drawn from a fixed seed so they look the same on every visit.
function Stripes({ seed, cols, color, delay = 0 }) {
  const bars = useMemo(() => {
    let s = seed;
    const rnd = () => (s = (s * 9301 + 49297) % 233280) / 233280;
    const out = [];
    for (let c = 0; c < cols; c++) {
      let y = Math.round(rnd() * 120);
      const segments = 1 + Math.floor(rnd() * 3);
      for (let k = 0; k < segments; k++) {
        const h = 60 + Math.round(rnd() * 160);
        out.push({ x: 40 + c * 22, y, h, w: rnd() > 0.7 ? 14 : 9, col: c });
        y += h + 8 + Math.round(rnd() * 18);
      }
    }
    return out;
  }, [seed, cols]);

  return (
    <svg viewBox={`0 0 ${cols * 22 + 120} 520`} aria-hidden="true">
      <g transform="skewX(-10) translate(60 0)">
        {bars.map((b, i) => (
          <motion.g
            key={i}
            initial={{ opacity: 0, y: 60 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.9, ease: [0.22, 1, 0.36, 1], delay: delay + b.col * 0.035 }}
          >
            <rect x={b.x} y={b.y} width={b.w} height={b.h} fill={color} />
          </motion.g>
        ))}
      </g>
    </svg>
  );
}

function Welcome({ onPick }) {
  return (
    <motion.div
      className="welcome"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -12, transition: { duration: 0.25 } }}
      transition={{ ...spring, delay: 0.35 }}
    >
      <p className="welcome-to">{t.welcomeTo}</p>
      <h1>{t.appName}</h1>
      <p className="intro">{t.intro}</p>
      <motion.div className="suggestions" initial="hidden" animate="show"
        variants={{ show: { transition: { staggerChildren: 0.08, delayChildren: 0.55 } } }}>
        {SUGGESTIONS.map((s) => (
          <motion.button
            key={s}
            dir="ltr"
            variants={{ hidden: { opacity: 0, y: 10 }, show: { opacity: 1, y: 0, transition: spring } }}
            whileHover={{ y: -2 }}
            whileTap={{ scale: 0.98 }}
            onClick={() => onPick(s)}
          >
            {s}
          </motion.button>
        ))}
      </motion.div>
    </motion.div>
  );
}

function Message({ msg }) {
  const [open, setOpen] = useState(false);
  const side = msg.role === "user" ? 1 : -1; // slide in from the side the bubble sits on
  return (
    <motion.div
      layout
      className={`msg ${msg.role}${msg.error ? " error" : ""}`}
      initial={{ opacity: 0, y: 14, scale: 0.97, x: 12 * side }}
      animate={{ opacity: 1, y: 0, scale: 1, x: 0 }}
      transition={spring}
    >
      <div className="text" dir="auto">{msg.text}</div>

      {msg.sources?.length > 0 && (
        <div className="sources">
          <button className="toggle" onClick={() => setOpen((o) => !o)}>
            <motion.span animate={{ rotate: open ? 90 : 0 }} transition={spring} className="chev">›</motion.span>
            {t.sources} ({msg.sources.length})
          </button>
          <AnimatePresence initial={false}>
            {open && (
              <motion.div
                className="source-list"
                initial={{ height: 0, opacity: 0 }}
                animate={{ height: "auto", opacity: 1 }}
                exit={{ height: 0, opacity: 0 }}
                transition={{ duration: 0.3, ease: [0.4, 0, 0.2, 1] }}
              >
                {msg.sources.map((s, i) => (
                  <motion.div key={s.id} className="src" initial={{ opacity: 0, x: -8 }}
                    animate={{ opacity: 1, x: 0 }} transition={{ ...spring, delay: 0.05 * i }}>
                    <b>{s.id}</b>
                    <span dir="auto">{s.text}</span>
                  </motion.div>
                ))}
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      )}

      {msg.seconds !== undefined && (
        <div className="meta">{msg.seconds}s{msg.tools?.length ? ` · ${msg.tools.join(", ")}` : ""}</div>
      )}
    </motion.div>
  );
}

function Typing({ label }) {
  return (
    <motion.div
      className="msg bot typing"
      initial={{ opacity: 0, y: 10, scale: 0.9 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, scale: 0.9, transition: { duration: 0.15 } }}
      transition={spring}
      role="status"
      aria-label={label}
    >
      {[0, 1, 2].map((i) => (
        <motion.span
          key={i}
          animate={{ y: [0, -5, 0], opacity: [0.4, 1, 0.4] }}
          transition={{ duration: 0.9, repeat: Infinity, delay: i * 0.15, ease: "easeInOut" }}
        />
      ))}
    </motion.div>
  );
}

// Sign in with Google (Google Identity Services). Google checks the password; the server only gets a signed token.
function SignIn({ auth, onSignedIn }) {
  const buttonRef = useRef(null);
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let cancelled = false;
    async function handle(response) {
      try {
        const data = await api("/api/login", { method: "POST", body: JSON.stringify({ credential: response.credential }) });
        if (!cancelled) onSignedIn(data.user);
      } catch (e) {
        if (!cancelled) setError(e.message);
      }
    }
    function render() {
      if (cancelled || !window.google?.accounts?.id || !buttonRef.current) return;
      window.google.accounts.id.initialize({ client_id: auth.client_id, callback: handle });
      window.google.accounts.id.renderButton(buttonRef.current, { theme: "outline", size: "large", text: "signin_with", shape: "pill", locale: "ar" });
      setReady(true);
    }
    if (window.google?.accounts?.id) render();
    else {
      const script = document.createElement("script");
      script.src = "https://accounts.google.com/gsi/client";
      script.async = true;
      script.onload = render;
      script.onerror = () => !cancelled && setError(t.signInFailed);
      document.head.appendChild(script);
    }
    return () => { cancelled = true; };
  }, [auth.client_id]);

  return (
    <div className="app signin-page">
      <div className="stripes stripes-top"><Stripes seed={7} cols={20} color="var(--teal-light)" /></div>
      <div className="stripes stripes-bottom"><Stripes seed={3} cols={22} color="var(--teal-dark)" delay={0.25} /></div>
      <motion.div className="signin-card" initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={spring} dir="rtl">
        <p className="welcome-to">{t.welcomeTo}</p>
        <h1>{t.appName}</h1>
        <h2>{t.signInTitle}</h2>
        <p className="intro">{t.signInBody}</p>
        <div ref={buttonRef} className="google-btn" />
        {!ready && !error && <p className="hint">{t.signInLoading}</p>}
        <p className="hint">{t.signInHint(auth.domain)}</p>
        {error && <p className="signin-error" role="alert">{error}</p>}
      </motion.div>
    </div>
  );
}

// Side panel: conversations, "My scores", sign out, delete my data.
function Drawer({ user, conversations, current, onClose, onNew, onOpen, onDelete, onSignedOut }) {
  const [confirming, setConfirming] = useState(false);

  async function signOut() {
    await api("/api/logout", { method: "POST", body: "{}" }).catch(() => {});
    onSignedOut();
  }
  async function deleteAll() {
    await api("/api/me", { method: "DELETE" }).catch(() => {});
    onSignedOut();
  }

  return (
    <>
      <motion.div className="scrim" onClick={onClose} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} />
      <motion.aside className="drawer" dir="rtl" initial={{ x: "100%" }} animate={{ x: 0 }} exit={{ x: "100%" }} transition={spring}>
        <div className="drawer-head">
          <div>
            <b>{user.name}</b>
            <span dir="ltr">{user.email}</span>
          </div>
          <button className="close" onClick={onClose} aria-label={t.cancel}>×</button>
        </div>

        <button className="new-chat" onClick={onNew}>+ {t.newChat}</button>

        <h3>{t.chats}</h3>
        {conversations.length === 0 && <p className="hint">{t.noChats}</p>}
        <ul className="conv-list">
          {conversations.map((c) => (
            <li key={c.id} className={c.id === current ? "current" : ""}>
              <button className="conv" onClick={() => onOpen(c.id)} dir="auto">{c.title}</button>
              <button className="conv-del" onClick={() => onDelete(c.id)} aria-label={t.deleteChat} title={t.deleteChat}>×</button>
            </li>
          ))}
        </ul>

        <Scores />

        <div className="drawer-foot">
          <button className="link" onClick={signOut}>{t.signOut}</button>
          {!confirming ? (
            <button className="link danger" onClick={() => setConfirming(true)}>{t.deleteData}</button>
          ) : (
            <div className="confirm">
              <p>{t.deleteConfirm}</p>
              <button className="danger-btn" onClick={deleteAll}>{t.deleteYes}</button>
              <button className="link" onClick={() => setConfirming(false)}>{t.cancel}</button>
            </div>
          )}
        </div>
      </motion.aside>
    </>
  );
}

function Scores() {
  const [courses, setCourses] = useState([]);
  const [scores, setScores] = useState({});
  const [status, setStatus] = useState({}); // "Course/Assessment" -> "saved" | error text

  useEffect(() => {
    api("/api/courses").then((d) => setCourses(d.courses)).catch(() => {});
    api("/api/scores").then((d) => setScores(d.scores)).catch(() => {});
  }, []);

  async function save(course, assessment, value) {
    const key = `${course}/${assessment}`;
    const old = scores[course]?.[assessment];
    if ((value === "" && old === undefined) || Number(value) === old) return;
    try {
      const d = await api("/api/scores", { method: "POST",
        body: JSON.stringify({ course_id: course, assessment_id: assessment, score: value === "" ? null : value }) });
      setScores(d.scores);
      setStatus((s) => ({ ...s, [key]: t.saved }));
    } catch (e) {
      setStatus((s) => ({ ...s, [key]: e.message }));
    }
  }

  return (
    <section className="scores">
      <h3>{t.scores}</h3>
      <p className="hint">{t.scoresHint}</p>
      {courses.map((c) => (
        <div key={c.id} className="course">
          <b dir="ltr">{c.id}</b>
          <div className="score-grid">
            {c.assessments.map((a) => {
              const key = `${c.id}/${a.id}`;
              return (
                <label key={a.id} className="score-row">
                  <span dir="ltr">{a.id} <small>{a.weight}%</small></span>
                  <input
                    id={`score-${c.id}-${a.id}`}
                    type="number" min="0" max="100" step="0.5" inputMode="decimal" dir="ltr"
                    defaultValue={scores[c.id]?.[a.id] ?? ""}
                    key={scores[c.id]?.[a.id] ?? "empty"}
                    onBlur={(e) => save(c.id, a.id, e.target.value.trim())}
                  />
                  {status[key] && <small className={status[key] === t.saved ? "ok" : "bad"}>{status[key]}</small>}
                </label>
              );
            })}
          </div>
        </div>
      ))}
    </section>
  );
}
