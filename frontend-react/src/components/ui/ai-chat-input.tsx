"use client";

import { forwardRef, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { CSSProperties, FormEvent } from "react";
import { ArrowUp, AudioLines, Check, ChevronDown, LoaderCircle, Mic, Paperclip, SlidersHorizontal, Square, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { Textarea } from "./textarea";
import "./ai-chat-input.css";

type Metadata = { model: string; effort: string; attachments: File[] };
export interface PromptInputProps {
  onSubmit?: (value: string, meta: Metadata) => void;
  placeholder?: string;
  className?: string;
  models?: string[];
  efforts?: string[];
  defaultValue?: string;
  value?: string;
  onChange?: (value: string) => void;
  maxAttachments?: number;
  maxLength?: number;
  pending?: boolean;
}

type Attachment = { file: File; url: string };
type SpeechResult = { isFinal: boolean; 0: { transcript: string } };
interface Recognition {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((event: {results: ArrayLike<SpeechResult>}) => void) | null;
  onerror: ((event: {error: string}) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type VoiceWindow = Window & {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition;
};
const defaultModels = ["GPT 5.5", "Opus 4.8", "Gemini 3.5 Flash", "Composer 2.5", "GLM 5.2"];
const defaultEfforts = ["Low", "Medium", "Max Effort"];

function Gallery({ item, origin, close }: { item: Attachment; origin: DOMRect; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const photo = useRef<HTMLImageElement>(null);
  const closing = useRef(false);
  function animate(reversed: boolean) {
    const image = photo.current;
    if (!image || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const rect = image.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const thumb = `translate(${origin.x - rect.x}px, ${origin.y - rect.y}px) scale(${origin.width / rect.width}, ${origin.height / rect.height})`;
    return image.animate([{transform: thumb}, {transform:"none"}], {
      direction: reversed ? "reverse" : "normal", duration: reversed ? 250 : 450,
      easing: reversed ? "ease-out" : "cubic-bezier(.175,.885,.32,1.275)", fill: "both",
    });
  }
  function dismiss() {
    if (closing.current) return;
    closing.current = true;
    const animation = animate(true);
    if (animation) animation.onfinish = close;
    else close();
  }
  useLayoutEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return <dialog ref={dialog} aria-label={item.file.name} className="prompt-gallery"
    onCancel={e => {e.preventDefault(); dismiss();}} onClick={e => {if(e.target === dialog.current) dismiss();}}>
    <img ref={photo} src={item.url} alt={item.file.name} onLoad={() => animate(false)} />
    <button type="button" aria-label="Fermer l’aperçu" onClick={dismiss}><X size={18}/></button>
  </dialog>;
}

export const PromptInput = forwardRef<HTMLDivElement, PromptInputProps>(function PromptInput({
  onSubmit, placeholder = "Votre question…", className, models = defaultModels, efforts = defaultEfforts,
  defaultValue = "", value: controlled, onChange, maxAttachments = 6, maxLength, pending = false,
}, ref) {
  const [local, setLocal] = useState(defaultValue);
  const [focused, setFocused] = useState(false);
  const [height, setHeight] = useState(68);
  const [model, setModel] = useState(models[0] ?? "");
  const [effort, setEffort] = useState(efforts[1] ?? efforts[0] ?? "");
  const [menu, setMenu] = useState(false);
  const [items, setItems] = useState<Attachment[]>([]);
  const [gallery, setGallery] = useState<{item: Attachment; origin: DOMRect} | null>(null);
  const [recording, setRecording] = useState(false);
  const [voiceError, setVoiceError] = useState("");
  const textarea = useRef<HTMLTextAreaElement>(null);
  const chooser = useRef<HTMLInputElement>(null);
  const modelButton = useRef<HTMLButtonElement>(null);
  const urls = useRef(new Set<string>());
  const recognition = useRef<Recognition | null>(null);
  const menuId = useId();
  const value = controlled ?? local;
  const expanded = focused || !!value || !!items.length || recording;
  const canSend = !!value.trim() || !!items.length;
  const voiceWindow = window as VoiceWindow;
  const Speech = voiceWindow.SpeechRecognition ?? voiceWindow.webkitSpeechRecognition;

  function change(text: string) {
    const next = maxLength === undefined ? text : text.slice(0, maxLength);
    if (controlled === undefined) setLocal(next);
    onChange?.(next);
  }
  useLayoutEffect(() => {
    const el = textarea.current;
    if (!el || !expanded) return;
    el.style.height = "0px";
    const measured = Math.min(160, Math.max(68, el.scrollHeight));
    el.style.height = measured + "px";
    setHeight(measured);
  }, [value, expanded]);
  useEffect(() => () => {
    if (recognition.current) {
      recognition.current.onend = recognition.current.onerror = recognition.current.onresult = null;
      recognition.current.abort();
    }
    urls.current.forEach(url => URL.revokeObjectURL(url));
  }, []);

  function remove(item: Attachment) {
    setItems(list => list.filter(other => other.url !== item.url));
    URL.revokeObjectURL(item.url);
    urls.current.delete(item.url);
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    if (!canSend || pending || recording) return;
    onSubmit?.(value, {model, effort, attachments: items.map(item => item.file)});
    change("");
    items.forEach(remove);
    setMenu(false);
    setFocused(false);
    textarea.current?.blur();
  }
  function dictate() {
    if (!Speech || recognition.current) return;
    const engine = new Speech();
    engine.lang = document.documentElement.lang || navigator.language;
    engine.interimResults = true;
    engine.continuous = true;
    engine.onresult = event => change([value, Array.from(event.results, r => r[0].transcript).join(" ")].filter(Boolean).join(" "));
    engine.onerror = () => setVoiceError("Dictée indisponible. Vous pouvez saisir votre question.");
    engine.onend = () => { recognition.current = null; setRecording(false); };
    setVoiceError(""); setFocused(true);
    try { engine.start(); recognition.current = engine; setRecording(true); }
    catch { setVoiceError("Le microphone est indisponible."); }
  }

  return <div ref={ref} className={cn("prompt-input", className)} data-expanded={expanded}
    style={{"--prompt-height": height + 48 + "px"} as CSSProperties}
    onFocus={() => setFocused(true)}
    onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) {setFocused(false); setMenu(false);} }}>
    {items.length > 0 && <div className="prompt-files">{items.map(item => <div key={item.url}>
      <button type="button" aria-label={'Aperçu de ' + item.file.name}
        onClick={e => setGallery({item, origin:e.currentTarget.getBoundingClientRect()})}><img src={item.url} alt=""/></button>
      <button type="button" aria-label={'Retirer ' + item.file.name} onClick={() => remove(item)}><X size={12}/></button>
    </div>)}</div>}
    <form className="prompt-card" onSubmit={submit}>
      <Textarea ref={textarea} rows={1} name="question" autoComplete="off" aria-label="Votre question"
        value={value} maxLength={maxLength} placeholder={placeholder} onChange={e => change(e.target.value)}
        onKeyDown={e => {
          if (e.nativeEvent.isComposing) return;
          if (e.key === "Enter" && !e.shiftKey) {e.preventDefault(); e.currentTarget.form?.requestSubmit();}
          if (e.key === "Escape" && !canSend) e.currentTarget.blur();
        }}/>
      <div className="prompt-toolbar" inert={!expanded}>
        {models.length > 0 && <div className="prompt-model"><button ref={modelButton} type="button" aria-expanded={menu}
          aria-controls={menuId} onClick={() => setMenu(!menu)}>{model} <ChevronDown size={12}/></button>
          {menu && <div id={menuId} className="prompt-options" onKeyDown={e => { if(e.key==="Escape"){setMenu(false);modelButton.current?.focus();} }}>
            {models.map(name => <button type="button" key={name} onClick={() => {setModel(name);setMenu(false);modelButton.current?.focus();}}>
              {name}{name===model && <Check size={12}/>}</button>)}
          </div>}
        </div>}
        {efforts.length > 0 && <button type="button" aria-label={'Effort : '+effort}
          onClick={() => setEffort(efforts[(efforts.indexOf(effort)+1)%efforts.length])}><SlidersHorizontal size={14}/><span key={effort} className="animate-in fade-in zoom-in-95">{effort}</span></button>}
        {maxAttachments > 0 ? <>
          <input ref={chooser} hidden type="file" accept="image/*" multiple onChange={e => {
            const accepted = Array.from(e.target.files ?? []).filter(f=>f.type.startsWith("image/")).slice(0,maxAttachments-items.length);
            e.target.value="";
            const added=accepted.map(file=>{const url=URL.createObjectURL(file);urls.current.add(url);return {file,url};});
            setItems(current=>[...current,...added]); textarea.current?.focus();
          }}/>
          <button type="button" aria-label="Ajouter une image" disabled={items.length>=maxAttachments} onClick={()=>chooser.current?.click()}><Paperclip size={15}/></button>
        </> : <span>Entrée pour envoyer</span>}
      </div>
      {recording || (!canSend && Speech && !pending) ? <button type="button" className="prompt-action" aria-label={recording?"Arrêter la dictée":"Dicter une question"}
        onClick={() => recording ? recognition.current?.stop() : dictate()}>{recording?<Square size={13}/>:<Mic size={15}/>}</button>
        : <button type="submit" className="prompt-action" aria-label="Envoyer" disabled={!canSend || pending}>
          {pending?<LoaderCircle size={15} className="animate-spin motion-reduce:animate-none"/>:<ArrowUp size={15} className="prompt-arrow"/>}
        </button>}
      {recording && <AudioLines className="prompt-wave animate-pulse motion-reduce:animate-none" aria-label="Dictée en cours" size={20}/>}
    </form>
    {voiceError && <p role="status" className="prompt-error">{voiceError}</p>}
    {gallery && <Gallery {...gallery} close={()=>setGallery(null)}/>}
  </div>;
});
