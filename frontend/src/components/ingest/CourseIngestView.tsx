"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowRight, ArrowUpRight, BookOpen, FileText, History, UploadCloud } from "lucide-react";
import { getLearnerProfile, getSamples, ingestCourse, listCourses, previewCoursePath, resetLearnerProfile } from "../../lib/api";
import type { CourseSummary, IngestResponse, LearnerLevel, LongTermProfilePublic, PreviewPathPublic, Sample } from "../../types/tutor";
import { errorLabels, signedTheta } from "../common/learning";
import OutlinePreview from "./OutlinePreview";

export const levels = { beginner: "基础入门", intermediate: "有一定基础", advanced: "基础扎实" };

type Props = {
  onOpen: (pathId: string, data?: IngestResponse) => void;
  connection: React.ReactNode;
};

function Landscape() {
  return <svg aria-hidden="true" viewBox="0 0 300 108" className="landscape" fill="none">
    <circle cx="207" cy="39" r="21" fill="#dfaf70" />
    {[0, 1, 2].map(layer =>
      <g key={layer} stroke="currentColor" opacity={[.32,.55,.85][layer]} strokeWidth=".85">
        {Array.from({ length: 13 }, (_, i) => {
          const y = i * 2;
          const ridge = [
            `M20 96 Q65 ${85+y} 119 ${33+y} T192 ${53+y} T291 64`,
            `M64 101 Q139 ${46+y} 164 ${55+y} T241 ${36+y} Q270 ${9+y} 300 59`,
            `M0 105 C86 ${106-y/4} 83 ${51+y} 144 ${72+y} S221 ${49+y} 300 92`,
          ][layer];
          return <path key={i} d={ridge + " V110 H0 Z"} fill="var(--bg-canvas)" />;
        })}
      </g>)}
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

  return <>
    <header className="masthead">
      <BookOpen size="1.55rem" /><h1>学习工作台</h1>
      <div className="ml-auto">{connection}</div>
      {courses.length > 0 && <details className="library">
        <summary><History size={16}/>历史课程</summary>
        <div>{courses.map(c =>
          <button key={c.course_id} disabled={busy} onClick={() => onOpen(c.path_id!)}>
            <span>{c.title}</span><small>{c.path_progress_pct}%</small>
          </button>)}</div>
      </details>}
    </header>
    <main className="ingest">
      <div className="intro"><h2>开始一段学习</h2><Landscape /></div>
      {hasHistory && <section className="long-profile" aria-label="长期学习档案">
        <div className="spread">
          <h3>长期学习档案</h3>
          <button className="link" disabled={resetting || busy} onClick={reset}>重置档案</button>
        </div>
        <dl>
          <div><dt>当前层次</dt><dd>{levels[profile.effective_level]}</dd></div>
          <div><dt>能力估计 θ</dt><dd>{signedTheta(profile.ability_theta)}</dd></div>
          <div><dt>独立评测</dt><dd>{profile.total_independent_evals} 次</dd></div>
          <div><dt>已结课</dt><dd>{profile.courses_completed_count} 门</dd></div>
          {profile.dominant_error_type && <div><dt>主要错因</dt><dd>{errorLabels[profile.dominant_error_type]}</dd></div>}
        </dl>
        {profileError && <p role="alert">{profileError}</p>}
      </section>}
      <form onSubmit={e => { e.preventDefault(); void start(true); }}>
        <fieldset disabled={busy || resetting}>
          <div className="flex items-center justify-between">
            <h3>教材</h3>
            <button type="button" className="link" onClick={() => {setTextMode(!textMode); setError("");}}>
              {textMode ? "上传文件" : "粘贴文本"}
            </button>
          </div>
          {textMode ? <textarea className="field source" aria-label="教材原文" autoFocus
            placeholder="在这里粘贴教材或讲义…" value={text} onChange={e => setText(e.target.value)} /> :
            <button type="button" className={`dropzone ${dragging ? "dragging" : ""}`}
              onClick={() => picker.current?.click()}
              onDragOver={e => {e.preventDefault(); setDragging(true);}}
              onDragLeave={() => setDragging(false)}
              onDrop={e => {e.preventDefault(); setDragging(false); choose(e.dataTransfer.files[0]);}}>
              {file ? <FileText size="1.8rem" /> : <UploadCloud size="1.8rem" />}
              <span>{file?.name || "拖入教材，或点击选择文件"}</span>
              <small>{file ? "点击更换文件" : "Markdown · TXT · PDF"}</small>
            </button>}
          <input hidden ref={picker} type="file" accept=".md,.txt,.pdf" aria-label="选择教材"
            onChange={e => {choose(e.target.files?.[0]); e.target.value = "";}} />
          <label>学习目标<input className="field" placeholder="学完这份教材，你希望能做什么？"
            value={goal} onChange={e => setGoal(e.target.value)} required /></label>
          <div className="level-row"><h3>当前基础</h3>
            <div className="segments" role="group" aria-label="当前基础">
              {(Object.keys(levels) as LearnerLevel[]).map(key =>
                <button type="button" key={key} aria-pressed={currentLevel === key}
                  onClick={() => setLevel(key)}>{levels[key]}</button>)}
            </div>
          </div>
          <input className="field" aria-label="前置背景" placeholder="已学过哪些相关内容？（选填）"
            value={background} onChange={e => setPrior(e.target.value)} />
          {error && <p role="alert">{error}</p>}
          <div className="ingest-actions">
            <button className="primary launch" disabled={!ready}>
              {busy ? "正在拆解教材，生成学习路径…" : <>预览学习路径 <ArrowRight size={17}/></>}
            </button>
            <button type="button" className="link" disabled={!ready} onClick={() => start(false)}
              aria-label="直接开始学习" aria-describedby="direct-description">直接开始学习
              <span className="sr-only" id="direct-description">跳过预览，<span>生成学习路径</span>后立即进入课堂。</span>
            </button>
          </div>
          {busy && <div role="progressbar" aria-label="生成学习路径" className="loading-line" />}
        </fieldset>
      </form>
      {samples.length > 0 && <section className="samples">
        <h3>试用示例教材 <small>实时动态拆解</small></h3>
        {samples.map(sample => <button disabled={busy || resetting} key={sample.sample_id} title={sample.description}
          onClick={() => start(false, sample)}><BookOpen size={16}/>{sample.title}<ArrowUpRight size={16}/></button>)}
      </section>}
      {offline && <button className="link mt-5" onClick={() => setReload(n => n + 1)}>重新加载示例与历史课程</button>}
    </main>
  </>;
}
