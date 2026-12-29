"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowRight, ArrowUpRight, BookOpen } from "lucide-react";
import { getLearnerProfile, getSamples, ingestCourse, listCourses, previewCoursePath, resetLearnerProfile } from "../../lib/api";
import type { CourseSummary, IngestResponse, LearnerLevel, LongTermProfilePublic, PreviewPathPublic, Sample } from "../../types/tutor";
import { errorLabels, signedTheta, thetaPosition } from "../common/learning";
import { InlineMath } from "../common/MarkdownMath";
import OutlinePreview from "./OutlinePreview";

export const levels = { beginner: "基础入门", intermediate: "有一定基础", advanced: "基础扎实" };

type Props = {
  onOpen: (pathId: string, data?: IngestResponse) => void;
  connection: React.ReactNode;
};

function Layers() {
  return <svg className="art" viewBox="0 0 410 130" aria-hidden="true">
    {Array.from({ length: 95 }, (_, i) =>
      <circle key={i} cx={25+i%19*20} cy={18+Math.floor(i/19)*22} r="1.1" fill="#dce5f5"/>)}
    <g stroke="#88aaef" strokeWidth="1.3" strokeLinejoin="round">
      <path fill="#e3edff" d="M130 77l74-36 76 36-76 39z"/>
      <path fill="#f3f7ff" d="M130 64l74-36 76 36-76 39z"/>
      <path fill="#fff" stroke="#5887ed" d="M130 51l74-36 76 36-76 39z"/>
    </g>
    {Array.from({ length: 14 }, (_, i) =>
      <path key={i} fill="none" stroke="#2861d9" d={`M${156+i*3} ${53+i*1.5} q14 -2 24 -19 t24 -4 t24 -2`}/>)}
    <path stroke="#9ab9f0" strokeDasharray="3 4" d="M78 51h48M284 51h48M204 97v24"/>
    <g fill="#3772ec"><circle cx="78" cy="51" r="3"/><circle cx="332" cy="51" r="3"/><circle cx="204" cy="116" r="3"/></g>
  </svg>;
}

function Cover({ variant }: { variant: number }) {
  return <svg className="book" viewBox="0 0 48 60" aria-hidden="true">
    <rect width="48" height="60" fill={["#244cbe","#08665e","#343e59"][variant]}/>
    <g fill="none" stroke="white" strokeWidth=".55" opacity=".82">
      {Array.from({ length: 15 }, (_, j) => variant === 0
        ? <ellipse key={j} cx="29" cy="35" rx="10" ry="23" transform={`rotate(${j*9} 29 35)`}/>
        : <path key={j} d={variant === 1 ? `M4 ${22+j*2} q15 20 22 0 t26 0` : `M4 ${30+j*2} l24 -17 22 13`}/>)}
    </g>
    <path fill="white" opacity=".7" d="M9 6h14v1H9zm0 3h8v1H9z"/>
    <path stroke="white" opacity=".35" d="M4 0v60"/>
  </svg>;
}

export default function CourseIngestView({ onOpen, connection }: Props) {
  const [samples, setSamples] = useState<Sample[]>([]);
  const [courses, setCourses] = useState<CourseSummary[]>([]);
  const [reload, setReload] = useState(0);
  const [offline, setOffline] = useState(false);
  const [textMode, setTextMode] = useState(false);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File>();
  const [goal, setGoal] = useState("");
  const [profile, setProfile] = useState<LongTermProfilePublic>();
  const [level, setLevel] = useState<LearnerLevel>();
  const [prior, setPrior] = useState<string>();
  const [draft, setDraft] = useState<PreviewPathPublic>();
  const [confirmReset, setConfirmReset] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [profileError, setProfileError] = useState("");
  const currentLevel = level ?? profile?.effective_level ?? "beginner";
  const background = prior ?? profile?.prior_knowledge ?? "";
  const hasHistory = profile && (profile.total_independent_evals > 0 ||
    profile.effective_level !== profile.declared_level || profile.updated_at != null);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const ready = goal.trim() && (textMode ? text.trim() : file);

  useEffect(() => {
    let current = true;
    async function loadProfile() {
      try {
        const saved = await getLearnerProfile();
        if (current) setProfile(saved);
      } catch {
        // Older servers can still create a course without a profile.
      }
    }
    void loadProfile();
    return () => { current = false; };
  }, []);

  async function reset() {
    if (resetting || busy) return;
    setResetting(true);
    setProfileError("");
    try {
      setProfile(await resetLearnerProfile());
      setLevel(undefined);
      setPrior(undefined);
    } catch {
      setProfileError("重置档案失败，原档案已保留，请重试。");
    } finally {
      setResetting(false);
      setConfirmReset(false);
    }
  }

  useEffect(() => {
    let current = true;
    setOffline(false);
    const failed = () => { if (current) setOffline(true); };
    getSamples().then(items => { if (current) setSamples(items); }).catch(failed);
    listCourses().then(items => {
      if (current) setCourses(items.filter(item => item.status === "ready" && item.path_id));
    }).catch(failed);
    return () => { current = false; };
  }, [reload]);

  function choose(input?: File) {
    if (!input || busy || resetting) return;
    if (!/\.(txt|md|pdf)$/i.test(input.name)) {
      setError("请选择 Markdown、TXT 或 PDF 文件。");
      setFile(undefined);
      return;
    }
    setError("");
    setFile(input);
    setTextMode(false);
  }

  async function start(preview: boolean, sample?: Sample) {
    if (busy || resetting || (!sample && !ready)) return;
    const fields = {
      learning_goal: goal.trim() || sample?.recommended_goal || "",
      prior_knowledge: background.trim(),
      // An explicit level resets theta on the server. Inherit the profile unless overridden.
      ...(!hasHistory || level ? { learner_level: currentLevel } : {}),
    };
    setBusy(true);
    setError("");
    try {
      const upload = new FormData();
      if (file) upload.append("file", file);
      for (const [name, value] of Object.entries(fields)) upload.append(name, value);
      const input = sample
        ? { ...fields, sample_id: sample.sample_id, title: sample.title }
        : textMode ? { ...fields, raw_text: text } : upload;
      if (preview) {
        const result = await previewCoursePath(input);
        setGoal(result.learning_goal);
        setDraft(result);
        setBusy(false);
      } else {
        const data = await ingestCourse(input);
        onOpen(data.mastery_path.id, data);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "导入失败，请重试。");
      setBusy(false);
    }
  }

  if (draft) return <OutlinePreview key={draft.draft_id} draft={draft} goal={goal} onGoal={setGoal}
    onBack={() => { setDraft(undefined); setError(""); }}
    regenerate={() => start(true)} generating={busy} generationError={error}
    onReady={data => onOpen(data.mastery_path.id, data)} />;

  const tick = Math.round(thetaPosition(profile?.ability_theta ?? 0) * .4);
  return <div className="creation">
    <header className="bar">
      <h1 className="brand line">
        <svg viewBox="0 0 32 32" aria-hidden="true" fill="var(--accent-primary)">
          <path d="M1 6l14 6v17L1 23zM17 12l14-6v17l-14 6z"/>
          <path d="M5 2l11 5 11-5v3l-11 5L5 5z" opacity=".6"/>
        </svg>学习工作台
      </h1>
      {connection}
    </header>
    {busy && <div role="progressbar" aria-label="生成学习路径" className="loading-line" />}
    <main className={courses.length || hasHistory ? "body" : "body empty-library"}>
      <form onSubmit={e => { e.preventDefault(); void start(true); }}>
        <fieldset disabled={busy || resetting}>
          <div className="pair top">
            <h2 className="headline">新建课程</h2>
            <div className="tabs">
              {["上传教材", "粘贴文本"].map((label, i) =>
                <button type="button" key={label} aria-pressed={textMode === !!i}
                  onClick={() => { setTextMode(!!i); setError(""); }}>{label}</button>)}
            </div>
          </div>
          {textMode ? <textarea className="field source" aria-label="教材原文" autoFocus
            placeholder="在这里粘贴教材或讲义…" value={text} onChange={e => setText(e.target.value)} /> :
            <button type="button" className={`source dropzone ${dragging ? "over" : ""}`}
              onClick={() => picker.current?.click()}
              onDragOver={e => {e.preventDefault(); setDragging(true);}}
              onDragLeave={() => setDragging(false)}
              onDrop={e => {e.preventDefault(); setDragging(false); choose(e.dataTransfer.files[0]);}}>
              <Layers/>
              <strong>{file?.name || "拖入教材，或点击选择文件"}</strong>
              <small>{file ? "点击更换文件" : "PDF · Markdown · TXT"}</small>
            </button>}
          <input hidden ref={picker} type="file" accept=".md,.txt,.pdf" aria-label="选择教材"
            onChange={e => {choose(e.target.files?.[0]); e.target.value = "";}} />
          {samples.length > 0 && <section className="samples">
            <span className="muted">示例教材</span>
            {samples.map(sample => <button type="button" disabled={busy || resetting} key={sample.sample_id} title={sample.description}
              onClick={() => start(false, sample)}><BookOpen size={16}/><InlineMath>{sample.title}</InlineMath><ArrowUpRight size={16}/></button>)}
          </section>}
          <label className="goal">学习目标<input className="field" placeholder="学完这份教材，你希望能做什么？"
            value={goal} onChange={e => setGoal(e.target.value)} required /></label>
          <div><h3 className="goal">学习起点</h3>
            <div className="levels" role="group" aria-label="当前基础">
              {(Object.keys(levels) as LearnerLevel[]).map((key,i) =>
                <button type="button" key={key} aria-pressed={currentLevel === key}
                  onClick={() => setLevel(key)}>
                  <span className="steps" aria-hidden="true">{[0,1,2].map(j =>
                    <i key={j} style={{ height: 6+j*4, opacity: j <= i ? 1 : .22 }}/>)}</span>{levels[key]}</button>)}
            </div>
          </div>
          <input className="field" aria-label="前置背景" placeholder="已学过哪些相关内容？（选填）"
            value={background} onChange={e => setPrior(e.target.value)} />
          {error && <p role="alert">{error}</p>}
          <div className="actions">
            <button type="button" className="link" disabled={!ready} onClick={() => start(false)}
              aria-label="直接开始学习" aria-describedby="direct-description">直接开始学习
              <span className="sr-only" id="direct-description">跳过预览，<span>生成学习路径</span>后立即进入课堂。</span>
            </button>
            <button className="cta" disabled={!ready}>
              {busy ? "正在拆解教材，生成学习路径…" : <>预览学习路径 <ArrowRight size={17}/></>}
            </button>
          </div>
        </fieldset>
        {offline && <button className="link mt-5" onClick={() => setReload(n => n + 1)}>重新加载示例与历史课程</button>}
      </form>
      <aside>
        {courses.length > 0 && <section aria-label="继续学习">
          <h2>继续学习</h2>
          <div className="library-list">{courses.map((c,i) =>
            <button className="course" key={c.course_id} disabled={busy || resetting} onClick={() => onOpen(c.path_id!)}>
              <Cover variant={i % 3}/>
              <span className="main">
                <strong><InlineMath>{c.title}</InlineMath></strong>
                <span className="line">
                  <span className="meter"><i style={{ width: c.path_progress_pct + "%" }}/></span>
                  <span className="mono">{c.path_progress_pct}%</span>
                </span>
              </span>
            </button>)}</div>
        </section>}
        {hasHistory && <section className="paper profile" aria-label="长期学习档案">
          <div className="pair loose">
            <h2>长期学习档案</h2>
            {confirmReset ? <div className="line">
              <button disabled={resetting} onClick={() => setConfirmReset(false)}>取消</button>
              <button disabled={resetting || busy} className="incorrect" onClick={reset}>确认重置</button>
            </div> : <button className="reset" disabled={busy} onClick={() => setConfirmReset(true)}>重置档案</button>}
          </div>
          <div className="pair">
            <strong>{levels[profile.effective_level]}</strong>
            <span className="mono">θ <span>{signedTheta(profile.ability_theta)}</span></span>
          </div>
          <div className="ticks" aria-hidden="true">{Array.from({ length: 41 }, (_, i) =>
            <i key={i} className={i === tick ? "now" : i < tick ? "on" : ""}/>)}</div>
          <dl className="metrics muted">
            <div><dt>独立评测</dt><dd>{profile.total_independent_evals} 次</dd></div>
            <div><dt>已结课</dt><dd>{profile.courses_completed_count} 门</dd></div>
            {profile.dominant_error_type && <div><dt>主要错因</dt><dd>{errorLabels[profile.dominant_error_type]}</dd></div>}
          </dl>
          {profileError && <p role="alert">{profileError}</p>}
        </section>}
      </aside>
    </main>
  </div>;
}
