"use client";

// Rellenar un formulario PDF escribiendo sobre la propia hoja (D-410): cada campo es un cuadro de verdad en su sitio, con su
// tamaño de letra, su alineación y sus casillas por carácter. En pantallas pequeñas un campo mediría unos pocos píxeles:
// ahí la hoja enseña lo escrito y, al tocar un campo, se va a su cuadro de la lista.
import type { FieldPlace, FieldValue, FieldValues, FormFieldInfo } from "@conversor/client-tools";
import { shownText } from "@conversor/client-tools/fieldvalues";
import { memo, type CSSProperties } from "react";

export type SetField = (name: string, value: FieldValue) => void;

const FILLABLE = ["text", "checkbox", "radio", "dropdown", "optionlist"];
/** Píxeles por punto a partir de los que se puede escribir en la hoja sin lupa. */
const READABLE = 0.9;

/** Si con ese ancho en pantalla (`px`) y esa página (`points`) los campos se pueden usar sobre la hoja. */
export const canTypeOnPage = (px: number, points: number) => points > 0 && px / points >= READABLE;

export const isFillable = (f: FormFieldInfo) => FILLABLE.includes(f.type) && !f.readOnly && !f.hidden;
/** Los que calcula el formulario no se escriben, pero se ven cambiar. */
const isShown = (f: FormFieldInfo) => isFillable(f) || Boolean(f.sum && !f.hidden);

export const fieldId = (name: string) => `campo-${name}`;
const text = (value: FieldValue | undefined) => (typeof value === "string" ? value : "");
const list = (value: FieldValue | undefined) => (Array.isArray(value) ? value : value ? [String(value)] : []);

/** Tamaño de letra, en puntos: el del campo o, si es automático, el que cabe (en el PDF lo ajusta la biblioteca igual). */
function letterSize(f: FormFieldInfo, place: FieldPlace, value: string): number {
  const { width, height } = place.rect;
  if (f.fontSize) return Math.min(f.fontSize, f.multiline ? f.fontSize : Math.max(4, height));
  if (f.multiline) return Math.min(12, Math.max(4, height * 0.72));
  if (f.comb) return Math.max(4, Math.min(height * 0.75, (width / (f.maxLength ?? 1)) * 1.4));
  return Math.max(4, Math.min(height * 0.72, width / (Math.max(1, value.length) * 0.52)));
}

interface ControlProps {
  field: FormFieldInfo;
  place: FieldPlace;
  value: FieldValue | undefined;
  pageWidth: number;
  pageHeight: number;
  onChange: SetField;
}

const FieldControl = memo(function FieldControl({
  field: f,
  place,
  value,
  pageWidth,
  pageHeight,
  onChange,
}: ControlProps) {
  const { x, y, width, height } = place.rect;
  // La hoja es un contenedor de consultas: 1cqw es una centésima de su ancho, a cualquier tamaño de pantalla.
  const unit = (points: number) => `${(points / pageWidth) * 100}cqw`;
  const box: CSSProperties = {
    left: `${(x / pageWidth) * 100}%`,
    top: `${(y / pageHeight) * 100}%`,
    width: `${(width / pageWidth) * 100}%`,
    height: `${(height / pageHeight) * 100}%`,
  };
  const shared = {
    className: "campo-pdf",
    title: f.label,
    "aria-label": f.label,
    required: f.required,
  };
  if (f.type === "checkbox")
    return (
      <input
        {...shared}
        type="checkbox"
        style={box}
        checked={Boolean(value)}
        onChange={(e) => onChange(f.name, e.target.checked)}
      />
    );
  if (f.type === "radio") {
    if (!place.option) return null;
    const label = place.label ?? `${f.label}: ${place.option}`;
    const on = value === place.option;
    return (
      <input
        {...shared}
        type="radio"
        name={`hoja-${f.name}`}
        style={box}
        title={label}
        aria-label={label}
        checked={on}
        onChange={() => onChange(f.name, place.option!)}
        // Volver a pulsar la opción elegida la quita: si no, un toque sin querer no tendría vuelta atrás.
        onClick={() => on && onChange(f.name, "")}
      />
    );
  }
  const written = text(value);
  const letters: CSSProperties = { ...box, fontSize: unit(letterSize(f, place, written)), textAlign: f.align };
  if (f.type === "optionlist" || (f.type === "dropdown" && !f.editable)) {
    const multiple = f.type === "optionlist";
    return (
      <select
        {...shared}
        style={{ ...letters, fontSize: unit(Math.min(multiple ? 10 : 12, f.fontSize || 99, height * 0.72)) }}
        multiple={multiple}
        value={multiple ? list(value) : written}
        onChange={(e) =>
          onChange(f.name, multiple ? Array.from(e.target.selectedOptions, (o) => o.value) : e.target.value)
        }
      >
        {!multiple && <option value="" />}
        {f.options?.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    );
  }
  const common = {
    ...shared,
    value: written,
    readOnly: Boolean(f.sum),
    maxLength: f.maxLength,
    placeholder: f.pattern,
    onChange: (e: { target: { value: string } }) => onChange(f.name, e.target.value),
    onBlur: () => {
      const tidy = shownText(f, written);
      if (tidy !== written) onChange(f.name, tidy);
    },
  };
  if (f.multiline) return <textarea {...common} style={{ ...letters, padding: `${unit(1)} ${unit(2)}` }} />;
  if (f.comb && f.maxLength) {
    const cell = unit(width / f.maxLength);
    return (
      <input
        {...common}
        autoComplete="off"
        data-peine
        style={{
          ...letters,
          textAlign: "left",
          // Un hueco más de los que hay, recortado: con el último carácter escrito, el cursor desplazaría el texto.
          width: `calc(${letters.width} + ${cell})`,
          clipPath: `inset(0 ${cell} 0 0)`,
          letterSpacing: `calc(${cell} - 1ch)`,
          textIndent: `calc((${cell} - 1ch) / 2)`,
          backgroundSize: `${cell} 100%`,
        }}
      />
    );
  }
  const options = f.type === "dropdown" ? `lista-${f.name}-${place.page}-${Math.round(y)}` : undefined;
  return (
    <>
      <input
        {...common}
        type={f.password ? "password" : "text"}
        inputMode={f.number ? "decimal" : undefined}
        autoComplete="off"
        list={options}
        style={{ ...letters, padding: `0 ${unit(2)}` }}
      />
      {options && (
        <datalist id={options}>
          {f.options?.map((option) => (
            <option key={option} value={option} />
          ))}
        </datalist>
      )}
    </>
  );
});

/** Los campos de una página, sobre ella. `live`: se escribe ahí mismo; si no, tocarlos lleva a la lista. */
export function FormLayer({
  source,
  width,
  height,
  fields,
  values,
  live,
  onChange,
  onPick,
}: {
  source: number;
  width: number;
  height: number;
  fields: FormFieldInfo[];
  values: FieldValues;
  live: boolean;
  onChange: SetField;
  onPick: (name: string) => void;
}) {
  return fields.filter(isShown).flatMap((f) =>
    f.places.map((place, i) => {
      if (place.page !== source) return null;
      const key = `${f.name}-${i}`;
      if (live)
        return (
          <FieldControl
            key={key}
            field={f}
            place={place}
            value={values[f.name]}
            pageWidth={width}
            pageHeight={height}
            onChange={onChange}
          />
        );
      const value = values[f.name];
      const marked = f.type === "radio" ? value === place.option : value === true;
      const content = f.type === "radio" || f.type === "checkbox" ? (marked ? "✕" : "") : list(value).join(", ");
      const size = letterSize(f, place, content);
      return (
        <button
          key={key}
          type="button"
          tabIndex={-1}
          aria-hidden="true"
          className="campo-pdf"
          onClick={() => onPick(f.name)}
          style={{
            left: `${(place.rect.x / width) * 100}%`,
            top: `${(place.rect.y / height) * 100}%`,
            width: `${(place.rect.width / width) * 100}%`,
            height: `${(place.rect.height / height) * 100}%`,
            fontSize: `${(size / width) * 100}cqw`,
            textAlign: f.align,
          }}
        >
          {f.password ? "•".repeat(content.length) : content}
        </button>
      );
    }),
  );
}

/** Los mismos campos en una lista, con su etiqueta: para el móvil y para los que no tienen sitio en la hoja. */
export function FormList({
  fields,
  values,
  onChange,
}: {
  fields: FormFieldInfo[];
  values: FieldValues;
  onChange: SetField;
}) {
  return fields.map((f) => {
    const id = fieldId(f.name);
    const label = <span className="text-sm">{f.label}</span>;
    const value = values[f.name];
    if (f.type === "checkbox")
      return (
        <label key={f.name} className="flex items-center gap-2">
          <input
            id={id}
            type="checkbox"
            checked={Boolean(value)}
            onChange={(e) => onChange(f.name, e.target.checked)}
          />
          {label}
        </label>
      );
    if (f.type === "radio")
      return (
        <fieldset key={f.name} className="flex flex-col gap-1">
          <legend>{label}</legend>
          {f.options?.map((option, i) => (
            <label key={option} className="flex items-center gap-2 text-sm">
              <input
                id={i ? undefined : id}
                type="radio"
                name={id}
                checked={value === option}
                onChange={() => onChange(f.name, option)}
                onClick={() => value === option && onChange(f.name, "")}
              />
              {f.places.find((p) => p.option === option)?.label ?? option}
            </label>
          ))}
        </fieldset>
      );
    if (f.type === "optionlist" || (f.type === "dropdown" && !f.editable)) {
      const multiple = f.type === "optionlist";
      return (
        <label key={f.name} className="flex flex-col gap-1">
          {label}
          <select
            id={id}
            className="field"
            multiple={multiple}
            value={multiple ? list(value) : text(value)}
            onChange={(e) =>
              onChange(f.name, multiple ? Array.from(e.target.selectedOptions, (o) => o.value) : e.target.value)
            }
          >
            {!multiple && <option value="">—</option>}
            {f.options?.map((option) => (
              <option key={option} value={option}>
                {option}
              </option>
            ))}
          </select>
        </label>
      );
    }
    const common = {
      id,
      className: "field",
      maxLength: f.maxLength,
      placeholder: f.pattern,
      value: text(value),
      onChange: (e: { target: { value: string } }) => onChange(f.name, e.target.value),
      onBlur: () => {
        const tidy = shownText(f, text(value));
        if (tidy !== text(value)) onChange(f.name, tidy);
      },
    };
    return (
      <label key={f.name} className="flex flex-col gap-1">
        {label}
        {f.multiline ? (
          <textarea {...common} rows={3} />
        ) : (
          <input
            {...common}
            type={f.password ? "password" : "text"}
            inputMode={f.number ? "decimal" : undefined}
            autoComplete="off"
            list={f.type === "dropdown" ? `${id}-opciones` : undefined}
          />
        )}
        {f.type === "dropdown" && (
          <datalist id={`${id}-opciones`}>
            {f.options?.map((option) => (
              <option key={option} value={option} />
            ))}
          </datalist>
        )}
      </label>
    );
  });
}
