import { useEffect, useRef, useState } from "react";
import type { ToolCallMessagePartComponent } from "@assistant-ui/react";
import { z } from "zod";
import { ToolFallback } from "./tool-fallback";

const setFieldResultSchema = z.object({
  ok: z.literal(true),
  field_id: z.string().min(1),
  value: z.unknown(),
});

type FormControl = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

const UNSUPPORTED_INPUT_TYPES = new Set([
  "file",
  "hidden",
  "submit",
  "button",
  "reset",
  "image",
  "checkbox",
  "radio",
]);

function isScalar(value: unknown): value is string | number {
  return typeof value === "string" || typeof value === "number";
}

function isScalarArray(value: unknown): value is Array<string | number> {
  return Array.isArray(value) && value.every(isScalar);
}

export function readSetFieldResult(value: unknown): z.infer<typeof setFieldResultSchema> | null {
  if (typeof value === "string") {
    try {
      value = JSON.parse(value);
    } catch {
      return null;
    }
  }
  const result = setFieldResultSchema.safeParse(value);
  return result.success ? result.data : null;
}

export function applyFieldValue(
  fieldId: string,
  value: unknown,
  root: ParentNode = document,
): boolean {
  const container = root instanceof Document ? root.getElementById("assistant-page-content") : root;
  const normalizedId = fieldId.trim();
  if (!container || !normalizedId || normalizedId === "csrfmiddlewaretoken" || value === undefined) {
    return false;
  }

  const controls = Array.from(
    container.querySelectorAll<FormControl>("input, textarea, select"),
  ).filter((el) => !el.disabled);

  let targets = controls.filter((el) => el.name === normalizedId);
  if (targets.length === 0) {
    targets = controls.filter((el) => el.id === normalizedId || el.id === `id_${normalizedId}`);
  }
  if (targets.length === 0) return false;

  const radios = targets.filter(
    (el): el is HTMLInputElement => el instanceof HTMLInputElement && el.type === "radio",
  );
  if (radios.length === targets.length) {
    if (!isScalar(value)) return false;
    const match = radios.find((el) => el.value === String(value));
    if (!match) return false;
    match.checked = true;
    match.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  const checkboxes = targets.filter(
    (el): el is HTMLInputElement => el instanceof HTMLInputElement && el.type === "checkbox",
  );
  if (checkboxes.length === targets.length) {
    if (checkboxes.length > 1 || Array.isArray(value)) {
      // Un gruppo di caselle vuole una lista: un valore singolo diventa una lista di un elemento.
      const list = isScalar(value) ? [value] : value;
      if (list !== null && !isScalarArray(list)) return false;
      const wanted = new Set((list ?? []).map(String));
      const available = new Set(checkboxes.map((el) => el.value));
      if ([...wanted].some((item) => !available.has(item))) return false;
      checkboxes.forEach((cb) => {
        cb.checked = wanted.has(cb.value);
      });
      checkboxes[0].dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    }

    const cb = checkboxes[0];
    if (typeof value === "boolean") {
      cb.checked = value;
    } else if (value === null) {
      cb.checked = false;
    } else if (isScalar(value)) {
      const normalized = String(value).toLowerCase();
      if (normalized === "true" || normalized === cb.value.toLowerCase()) cb.checked = true;
      else if (normalized === "false" || normalized === "") cb.checked = false;
      else return false;
    } else {
      return false;
    }
    cb.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  const el = targets[0];

  if (el instanceof HTMLSelectElement) {
    const options = Array.from(el.options);
    const available = new Set(options.map((opt) => opt.value));

    if (el.multiple) {
      const list = isScalar(value) ? [value] : value;
      if (list !== null && !isScalarArray(list)) return false;
      const wanted = new Set((list ?? []).map(String));
      if ([...wanted].some((item) => !available.has(item))) return false;
      options.forEach((opt) => {
        opt.selected = wanted.has(opt.value);
      });
      el.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    }

    if (value !== null && !isScalar(value)) return false;
    const nextValue = value === null ? "" : String(value);
    if (!available.has(nextValue)) return false;
    el.value = nextValue;
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  if (el instanceof HTMLInputElement && UNSUPPORTED_INPUT_TYPES.has(el.type)) {
    return false;
  }

  if (value !== null && !isScalar(value)) return false;
  const wanted = value === null ? "" : String(value);
  el.value = wanted;
  el.dispatchEvent(new Event("change", { bubbles: true }));
  // Un input di data, ora o numero scarta un valore che non sa leggere e resta vuoto.
  return wanted === "" || el.value !== "";
}

/**
 * Applica al modulo aperto il valore restituito da set_field e mostra lo stato del tool: non riuscito se
 * l'agente ha rifiutato il valore (ok: false) o se il modulo non ha potuto prenderlo.
 */
export const SetFieldTool: ToolCallMessagePartComponent = (props) => {
  const appliedKeyRef = useRef<string | null>(null);
  const [notApplied, setNotApplied] = useState(false);
  const parsed = props.isError ? null : readSetFieldResult(props.result);
  const refused = props.result !== undefined && parsed === null;

  useEffect(() => {
    if (!parsed) return;
    const key = `${props.toolCallId}:${JSON.stringify(parsed)}`;
    if (appliedKeyRef.current === key) return;
    appliedKeyRef.current = key;
    setNotApplied(!applyFieldValue(parsed.field_id, parsed.value));
  }, [parsed, props.toolCallId]);

  return <ToolFallback {...props} isError={Boolean(props.isError) || refused || notApplied} />;
};