import { useState } from "react";

import {
  previewRecon,
  saveColumnChoice,
  type ColumnChoice,
  type ColumnOptions,
  type ReconPreview,
  type ReconRun,
  type Rerun,
} from "../api";
import { message } from "./ReconRunView";

// Chọn lại cột dùng để ghép cho một cặp bảng (docs/DECISIONS.md 2026-12-08): hệ thống tự chọn
// theo số đo trên dữ liệu, người dùng đổi được khi nó đoán sai. Lựa chọn được lưu theo cặp bảng
// và dùng ở mọi lần chạy sau, kể cả đối soát cả chuỗi. Mỗi lựa chọn ghi kèm con số đã đo để
// người dùng biết cột nào hợp (tỷ lệ mã có ở bảng kia, tỷ lệ số tiền bằng nhau).

const percent = (rate: number) => `${Math.round(rate * 100)}%`;

/** Giá trị của ô chọn "cách ghép": AUTO, NONE, EXTRACT hoặc COLUMNS:<cột trái>:<cột phải>. */
function keyValue(choice: ColumnChoice | null): string {
  if (!choice || choice.key === "AUTO") return "AUTO";
  return choice.key === "COLUMNS" ? `COLUMNS:${choice.key_left}:${choice.key_right}` : choice.key;
}

function amountValue(choice: ColumnChoice | null): string {
  return choice?.amount_left && choice.amount_right ? `${choice.amount_left}:${choice.amount_right}` : "AUTO";
}

/** Đọc lại hai ô chọn thành lựa chọn gửi backend. */
function toChoice(key: string, amount: string): ColumnChoice {
  const [mode, keyLeft, keyRight] = key.split(":");
  const [amountLeft, amountRight] = amount === "AUTO" ? [null, null] : amount.split(":");
  return {
    key: mode as ColumnChoice["key"],
    key_left: mode === "COLUMNS" ? (keyLeft ?? null) : null,
    key_right: mode === "COLUMNS" ? (keyRight ?? null) : null,
    amount_left: amountLeft ?? null,
    amount_right: amountRight ?? null,
  };
}

type FieldsProps = {
  options: ColumnOptions;
  choice: ColumnChoice | null;
  busy: boolean;
  onSave: (choice: ColumnChoice) => void;
};

/** Hai ô chọn: cách ghép theo mã và cặp cột tiền. Đổi là lưu ngay. */
export function ColumnChoiceFields({ options, choice, busy, onSave }: FieldsProps) {
  const key = keyValue(choice);
  const amount = amountValue(choice);
  // Cặp cột hệ thống đang dùng khi để "tự chọn" (ghi trong nhãn để người dùng thấy).
  const current = options.current;
  const autoKey =
    current.key === "EXTRACT"
      ? "tách mã từ nội dung"
      : current.key === "NONE"
        ? "không dùng mã"
        : options.keys.find((item) => item.left === current.key_left && item.right === current.key_right)?.label;
  const autoAmount = options.amounts.find(
    (item) => item.left === current.amount_left && item.right === current.amount_right,
  )?.label;

  return (
    <fieldset className="column-choice" disabled={busy}>
      <legend>Cột dùng để ghép</legend>
      <label>
        <span>Ghép theo mã</span>
        <select value={key} onChange={(event) => onSave(toChoice(event.target.value, amount))}>
          <option value="AUTO">
            Tự chọn{choice === null || choice.key === "AUTO" ? (autoKey ? ` (đang dùng: ${autoKey})` : "") : ""}
          </option>
          {options.keys.map((item) => (
            <option key={`${item.left}:${item.right}`} value={`COLUMNS:${item.left}:${item.right}`}>
              {item.label} · {percent(item.match_rate)} mã có ở bảng kia
            </option>
          ))}
          {options.can_extract && <option value="EXTRACT">Tách mã từ nội dung chuyển khoản</option>}
          <option value="NONE">Không dùng mã (ghép theo số tiền, ngày, tên)</option>
        </select>
      </label>
      <label>
        <span>Cột số tiền</span>
        <select value={amount} onChange={(event) => onSave(toChoice(key, event.target.value))}>
          <option value="AUTO">
            Tự chọn{amount === "AUTO" && autoAmount ? ` (đang dùng: ${autoAmount})` : ""}
          </option>
          {options.amounts.map((item) => (
            <option key={`${item.left}:${item.right}`} value={`${item.left}:${item.right}`}>
              {item.label} · {percent(item.equal_rate)} bằng nhau
            </option>
          ))}
        </select>
      </label>
      <p className="column-choice__hint">
        Lựa chọn được nhớ cho cặp bảng này và dùng ở mọi lần đối soát sau, kể cả cả chuỗi.
      </p>
    </fieldset>
  );
}

type PairProps = { run: ReconRun; chainId: string; onRerun: (target: Rerun) => void };

/** Một cặp trong chuỗi: xem cấu hình đã dùng, mở ra chọn lại cột; lưu xong chạy lại cả chuỗi. */
export function PairColumns({ run, chainId, onRerun }: PairProps) {
  const [preview, setPreview] = useState<ReconPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!run.left || !run.right) return null;
  const pair = { left_table_id: run.left.id, right_table_id: run.right.id };

  // Chỉ hỏi các lựa chọn khi người dùng mở khối (đỡ tính lại cấu hình cho mọi cặp).
  function load(open: boolean) {
    if (!open || preview) return;
    previewRecon(pair)
      .then((data) => {
        setPreview(data);
        setError(null);
      })
      .catch((reason: unknown) => setError(message(reason, "Không tải được các cột chọn được.")));
  }

  async function save(choice: ColumnChoice) {
    setBusy(true);
    try {
      const reply = await saveColumnChoice({ ...pair, ...choice, chain_id: chainId });
      setPreview(reply);
      setError(null);
      if (reply.rerun) onRerun(reply.rerun);
    } catch (reason) {
      setError(message(reason, "Không dùng được lựa chọn này."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="recon-config pair-columns" onToggle={(event) => load(event.currentTarget.open)}>
      <summary>
        <span className="recon-config__title">Cấu hình cặp này</span>
        <span className="recon-config__brief">
          {run.config.labels.key_left
            ? `Ghép theo ${run.config.labels.key_left.toLowerCase()}`
            : "Ghép theo số tiền và ngày"}
          {" · so "}
          {(run.config.labels.amount_left ?? "số tiền").toLowerCase()}
        </span>
      </summary>
      <div className="recon-config__body">
        <ul className="recon-config__lines">
          {run.config.description.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        {error && <p className="notice notice--error" role="alert">{error}</p>}
        {preview ? (
          <ColumnChoiceFields options={preview.columns} choice={preview.choice} busy={busy} onSave={(choice) => void save(choice)} />
        ) : (
          !error && <p className="notice">Đang tải các cột chọn được…</p>
        )}
        {busy && <p className="column-choice__hint">Đang lưu và chạy lại cả chuỗi…</p>}
      </div>
    </details>
  );
}
