# Knowledge Base: Clear-Only Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Settle `kb-remove-single-doc` by deciding the knowledge base is replace-all or clear-all only: remove the disabled per-document delete buttons and the `UNIMPLEMENTED` marker, and make the screen say so.

**Architecture:** No backend change. The PC already supports "upload replaces everything" (`knowledge_begin` to `knowledge_commit`) and `knowledge_clear`. The ClearLens Settings screen already has **Clear Knowledge Base**. This plan deletes the per-document trash button that can never work and clarifies the copy.

**Tech Stack:** Next.js static export in `web-ui/`, Playwright.

## Global Constraints

- Do not change `accessible_ai/knowledge.py`, `server.py` or the WebSocket protocol.
- Keep the confirmation before an upload replaces an existing knowledge base, and keep **Clear Knowledge Base** as the only deletion control.
- `accessible_ai/web/` is generated; rebuild with `npm run build` in `web-ui/`.
- Do not remove other `UNIMPLEMENTED` markers (`image-reviewer`, and any other feature still open).

## File Structure

| File | Responsibility |
| --- | --- |
| `web-ui/components/SettingsView.tsx` | Remove the disabled per-document button and its marker; clarify copy. |
| `tests/e2e_clearlens.py` | Browser check that the list has no per-document delete and Clear works. |
| `README.md`, `AGENTS.md` | Drop `kb-remove-single-doc` from the unimplemented list. |

---

### Task 1: Remove the per-document delete button and say what the screen does

**Files:**
- Modify: `web-ui/components/SettingsView.tsx` (knowledge list item, about line 480-505)
- Modify: `tests/e2e_clearlens.py`, `README.md`, `AGENTS.md`

**Interfaces:**
- Consumes: `backend.clearKnowledge()`, `backend.replaceKnowledge(files, onProgress)`, `knowledge.documents: string[]` (unchanged).
- Produces: none (UI cleanup).

- [ ] **Step 1: Write the failing browser check**

Add to `ClearLensTests` in `tests/e2e_clearlens.py` (create the file from the chat-conversations plan Task 7 first if it does not exist yet):

```python
    def test_knowledge_base_is_replace_or_clear_only(self):
        notes = Path(self.temp.name) / "notes.txt"
        notes.write_text("The cafe opens at nine.")
        self.page.get_by_role("button", name="Open settings").click()
        self.page.set_input_files("input[aria-label='Choose knowledge base documents']", str(notes))
        expect(self.page.get_by_text("notes.txt").first).to_be_visible(timeout=10000)
        self.assertEqual(self.page.get_by_role("button", name="Remove notes.txt (unimplemented)").count(), 0)
        self.assertEqual(self.page.get_by_role("button", name="Remove notes.txt").count(), 0)
        self.page.get_by_role("button", name="Clear Knowledge Base").click()
        expect(self.page.get_by_text("Knowledge base cleared.")).to_be_visible(timeout=10000)
        expect(self.page.get_by_text("Knowledge base is currently empty.")).to_be_visible()
```

Run: `python tests/e2e_clearlens.py`
Expected: FAIL on the first `assertEqual` (the disabled "Remove notes.txt (unimplemented)" button still exists).

- [ ] **Step 2: Remove the button**

In `web-ui/components/SettingsView.tsx`, replace the whole `<li>` for a knowledge document (the block containing `UNIMPLEMENTED(kb-remove-single-doc)`) with:

```tsx
              <li
                key={name}
                className="flex min-h-[56px] items-center rounded-xl border border-[#2E3444] bg-[#0F1218] px-4 py-2"
              >
                <p className="min-w-0 flex-1 truncate text-sm font-semibold text-[#F8FAFC] sm:text-base">
                  {name}
                </p>
              </li>
```

In the knowledge card's intro paragraph change "Each upload replaces the current collection." to "Each upload replaces the whole collection, and Clear removes all of it." If the `Trash2` import is still used by the Clear button, keep it; remove any now-unused import.

- [ ] **Step 3: Typecheck, build, run**

Run (in `web-ui/`): `npx tsc --noEmit && npm run build`; then from the repo root `python tests/e2e_clearlens.py`
Expected: PASS, no console errors.

- [ ] **Step 4: Docs and marker check**

In `README.md` and `AGENTS.md` remove `kb-remove-single-doc` / "removing a single knowledge document" from the unimplemented lists, and state that the knowledge base is replace-all or clear-all. Run `grep -rn "kb-remove-single-doc" .` (excluding `node_modules` and `accessible_ai/web/_next`) and expect no matches.

- [ ] **Step 5: Commit**

```bash
git add web-ui accessible_ai/web tests/e2e_clearlens.py README.md AGENTS.md
git commit -m "Make the knowledge base replace-all or clear-all"
```

---

## Self-Review

- **Spec coverage:** the request was that `kb-remove-single-doc` should just be clearing the whole knowledge base. That control already works, so the plan removes the dead per-document control and records the decision. No backend work is hidden here.
- **Placeholder scan:** none.
- **Type consistency:** only existing names (`knowledge.documents`, `clearKnowledge`, `replaceKnowledge`) are used.
