import { test } from "node:test";
import assert from "node:assert/strict";
import { applyFieldValue, readSetFieldResult } from "../src/components/tools/set-field.tsx";
import { readTicketResult } from "../src/components/tools/ticket-suggestions.tsx";
import {
  FIELD_UPDATE_EVENT,
  readFieldValue,
  reduceFieldUpdate,
} from "../src/django/use-ticket-form.ts";
import { createI18n } from "../src/i18n/index.tsx";

test("unsupported languages fall back to English", () => {
  for (const language of ["fr", "de-DE", "es_ES"]) {
    const t = createI18n(language);
    assert.equal(t("Invia"), "Send");
    assert.equal(t("Mostra un’altra richiesta", 2), "Show 2 more requests");
  }
  assert.equal(createI18n("it-IT")("Invia"), "Invia");
  assert.equal(createI18n("en-US")("Invia"), "Send");
  assert.equal(createI18n()("Invia"), "Invia");
});

test("ticket results reject malformed data and unsafe URLs", () => {
  const ticket = {
    category_id: 1,
    title: "Certificato",
    structure_name: "Segreteria",
    url: "/ticket/1/",
  };
  assert.deepEqual(readTicketResult({ tickets: [ticket] }), { tickets: [ticket] });
  assert.deepEqual(readTicketResult(JSON.stringify({ tickets: [ticket] })), { tickets: [ticket] });
  assert.deepEqual(readTicketResult({ tickets: [] }), { tickets: [] });
  for (const url of [
    "//evil.test",
    "https://evil.test/",
    "/\\evil.test",
    "/ticket/\n1/",
    "/ticket/1/\n",
    "/ticket/\u0000",
    "/ticket/\u007f",
    "javascript:alert(1)",
  ])
    assert.equal(readTicketResult({ tickets: [{ ...ticket, url }] }), null);
  for (const result of [
    null,
    "{",
    { tickets: [{}] },
    { tickets: [{ ...ticket, category_id: -1 }] },
  ])
    assert.equal(readTicketResult(result), null);
});

test("readFieldValue and FIELD_UPDATE_EVENT handle edits, cleared values, and category resets", () => {
  class FakeInput {
    constructor(props) {
      Object.assign(this, props);
    }
  }
  class FakeSelect {
    constructor(props) {
      Object.assign(this, props);
    }
  }
  globalThis.HTMLInputElement = FakeInput;
  globalThis.HTMLSelectElement = FakeSelect;

  const emptyRoot = { querySelectorAll: () => [] };
  assert.equal(readFieldValue(new FakeInput({ type: "text", value: "Oggetto" }), emptyRoot), "Oggetto");
  assert.equal(readFieldValue(new FakeInput({ type: "text", value: "" }), emptyRoot), "");
  assert.equal(readFieldValue(new FakeInput({ type: "checkbox", checked: true }), emptyRoot), true);

  const cb1 = new FakeInput({ type: "checkbox", name: "tags", value: "a", checked: true });
  const cb2 = new FakeInput({ type: "checkbox", name: "tags", value: "b", checked: false });
  assert.deepEqual(readFieldValue(cb1, { querySelectorAll: () => [cb1, cb2] }), ["a"]);

  const multi = new FakeSelect({ multiple: true, selectedOptions: [{ value: "1" }, { value: "2" }] });
  assert.deepEqual(readFieldValue(multi, emptyRoot), ["1", "2"]);

  const target = new EventTarget();
  let syncState = { category_id: 12, form_fields: {} };
  target.addEventListener(FIELD_UPDATE_EVENT, (event) => {
    syncState = reduceFieldUpdate(syncState, event.detail);
  });

  target.dispatchEvent(
    new CustomEvent(FIELD_UPDATE_EVENT, {
      detail: { category_id: 12, field_id: "subject", value: "Richiesta" },
    }),
  );
  assert.deepEqual(syncState, { category_id: 12, form_fields: { subject: "Richiesta" } });

  target.dispatchEvent(
    new CustomEvent(FIELD_UPDATE_EVENT, {
      detail: { category_id: 12, field_id: "subject", value: "" },
    }),
  );
  assert.deepEqual(syncState, { category_id: 12, form_fields: { subject: "" } });

  target.dispatchEvent(
    new CustomEvent(FIELD_UPDATE_EVENT, {
      detail: { category_id: 99, field_id: null, value: null, reset: true },
    }),
  );
  assert.deepEqual(syncState, { category_id: 99, form_fields: {} });
});