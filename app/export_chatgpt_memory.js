/* Saves what ChatGPT's settings hold about you to one file, word for word. Nothing is judged, sorted or rewritten.

   把 ChatGPT 设置里关于你的内容原样存成一个文件，不分析、不分类、不改写。

   It reads four things from chatgpt.com, the only site it talks to:
     1. who is signed in, so that two accounts are not mixed up
     2. every saved memory
     3. the memory summary
     4. custom instructions
   It changes nothing. Your sign-in is used for these requests only: it is not shown, saved or sent elsewhere.

   To run it: sign in at chatgpt.com, open Chrome's View > Developer > JavaScript Console, paste all of this, press Return.
   Chrome may ask you to type "allow pasting" first. */
(async () => {
  "use strict";
  const T = (en, zh) => /^zh/i.test(navigator.language) ? zh : en;
  if (location.origin !== "https://chatgpt.com") return console.error(T("Run this on chatgpt.com.", "请在 chatgpt.com 页面运行。"));

  // Every address starts with "/", so nothing can go to another site; a redirect is refused.
  const ask = async (path, options = {}) => {
    const reply = await fetch(path, {...options, redirect: "error", signal: AbortSignal.timeout(120000)});
    if (!reply.ok) throw new Error("HTTP " + reply.status);
    return reply.text();
  };
  let session = {};
  try { session = JSON.parse(await ask("/api/auth/session")) || {}; } catch {}
  if (!session.accessToken) return console.error(T("Sign in to ChatGPT first.", "请先登录 ChatGPT。"));
  const headers = {Authorization: "Bearer " + session.accessToken};
  if (session.account?.id) headers["chatgpt-account-id"] = session.account.id;

  const problems = [];
  const part = async (name, read) => {
    try { return await read(); } catch (e) { problems.push(`${name}: ${e.message}`); return null; }
  };
  const memories = await part("saved memories", async () => {
    const all = JSON.parse(await ask("/backend-api/memories?include_memory_entries=true", {headers}));
    if (!Array.isArray(all?.memories)) throw new Error("unexpected reply");
    // The page is not known to split this list. If it ever does, say so instead of passing off a part as the whole.
    if (all.has_more || all.cursor || all.next_cursor) problems.push("saved memories: ChatGPT sent only a part of the list");
    return all;
  });
  // The summary is sent piece by piece. The pieces are kept as sent, next to the text they make up.
  const summary = await part("memory summary", async () => {
    const received = await ask("/backend-api/memories/about_you/summary/stream?source=personalization-setting", {method: "POST", headers: {...headers, "Content-Type": "application/json", Accept: "text/event-stream"}, body: "{}"});
    const events = received.split(/\r?\n\r?\n/).map(block => {
      const lines = block.split(/\r?\n/), of = name => lines.filter(l => l.startsWith(name + ":")).map(l => l.slice(name.length + 1).trim()).join("\n");
      try { return {name: of("event"), data: JSON.parse(of("data"))}; } catch { return {}; }
    });
    const done = events.find(e => e.name === "done")?.data;
    const sections = done?.sections || events.filter(e => e.name === "section").map(e => e.data.section).filter(Boolean);
    if (!done) problems.push("memory summary: it stopped before the end");
    return {generated_at: done?.generatedAtIso || events.find(e => e.name === "started")?.data?.generatedAtIso || "", sections, received};
  });
  const instructions = await part("custom instructions", async () => JSON.parse(await ask("/backend-api/user_system_messages", {headers})));
  if (!memories && !summary && !instructions) return console.error(T("Nothing could be read, so no file was saved.", "什么都没读到，没有保存文件。"), problems);

  const now = new Date(), two = n => String(n).padStart(2, "0");
  const file = {
    format: "agentvault-chatgpt-memory", version: 1, exported_at: now.toISOString(),
    account: {id: session.user?.id || "", email: session.user?.email || "", workspace: session.account?.id || ""},
    problems, memories, summary, instructions,
  };
  const who = (file.account.email.split("@")[0] || "account").replace(/[^\w.-]/g, "_");
  const name = `chatgpt-memory-${who}-${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}-${two(now.getHours())}${two(now.getMinutes())}.json`;
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(file, null, 2) + "\n"], {type: "application/json"}));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60000);

  const n = memories?.memories.length ?? 0, s = summary?.sections.length ?? 0;
  console.log(T(`Saved ${name}\nAccount: ${file.account.email}\nSaved memories: ${n}. Sections of the memory summary: ${s}. Custom instructions: ${instructions ? "read" : "not read"}.`,
    `已保存 ${name}\n账号：${file.account.email}\n已保存的记忆：${n} 条；记忆总结：${s} 段；自定义指令：${instructions ? "已读取" : "没读到"}。`));
  if (problems.length) console.warn(T("Not everything could be read:", "有内容没读全："), problems);
})();
