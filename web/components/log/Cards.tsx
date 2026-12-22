"use client";

import { ArrowUpRight, Check, ChevronDown } from "lucide-react";
import Link from "next/link";
import { type ReactNode, useState } from "react";

import {
  ACTION_LABEL,
  agentLabel,
  agentOf,
  type DecisionEntry,
  type DisagreementEntry,
  type FeedItem,
  type LogIndex,
  type LogText,
  payloadFigures,
  primaryElement,
  proposalOf,
  REJECTED_BY,
  type RejectionEntry,
  relatedElements,
  type RetroEntry,
  retroFlag,
  type ReviewEntry,
  type SteeringEntry,
  stageLabel,
  steeringVerdict,
  itemStages,
  text,
  untranslated,
  whatText,
} from "@/lib/decisions";
import { eur, num } from "@/lib/labels";
import { href3d } from "@/lib/links";
import type { Figure, Manifest } from "@/lib/types";

import FigureRow from "../panel/FigureRow";
import styles from "./log.module.css";

function capitalize(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

export interface CardContext {
  runId: string;
  manifest: Manifest;
  index: LogIndex;
  language: string;
  focus: string | null;
}

/** An agent's text: the translation, or the agent's own (English) words, marked. */
export function T({ t, language }: { t: LogText | null | undefined; language: string }) {
  if (!t) return null;
  const en = untranslated(t, language);
  return (
    <>
      <span lang={en ? "en" : undefined}>{text(t)}</span>
      {en && (
        <span className={styles.en} title="Ikke oversat: agentens egen tekst">
          EN
        </span>
      )}
    </>
  );
}

/** Folded parts of a card: a row of buttons, and the open part below it (one at a time). */
function Folds({ parts }: { parts: { label: string; body: ReactNode }[] }) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <>
      <div className={styles.meta}>
        {parts.map((part, i) => (
          <button
            key={part.label}
            className={styles.foldButton}
            aria-expanded={open === i}
            onClick={() => setOpen(open === i ? null : i)}
          >
            {part.label}
            <ChevronDown size={13} strokeWidth={1.25} />
          </button>
        ))}
      </div>
      {open !== null && parts[open] && <div className={styles.details}>{parts[open].body}</div>}
    </>
  );
}

function Price({ figure, label }: { figure: Figure | null; label?: string }) {
  if (!figure) return null;
  return (
    <span className={styles.price} title={label}>
      {eur(figure.value)} EUR<small>{figure.estimate !== undefined ? "est." : "kilde"}</small>
    </span>
  );
}

/** "S-PE · Procesingeniør · forslag P1". */
function Who({ refs }: { refs: string[] }) {
  const agents = [...new Set(refs.map(agentOf))];
  const proposals = refs.map(proposalOf).filter(Boolean);
  return (
    <span className={styles.who}>
      {agents
        .map((a) => {
          const role = agentLabel(a);
          return role ? `${a} · ${role}` : a;
        })
        .join(", ")}
      {proposals.length > 0 && <span className="muted"> · forslag {proposals.join(", ")}</span>}
    </span>
  );
}

function Chips({ item, ctx }: { item: FeedItem; ctx: CardContext }) {
  const ids = relatedElements(item, ctx.index);
  const stages = itemStages(item, ctx.index);
  if (!ids.length && !stages.length) return null;
  return (
    <>
      {stages.length > 0 && <span>{stages.map(stageLabel).join(", ")}</span>}
      {ids.length > 0 && (
        <span className={styles.chips}>
          {ids.map((id) => (
            <Link key={id} className={styles.chip} href={href3d(ctx.runId, item.round, id)} title="Vis i 3D">
              {id.startsWith("legacy:") ? "eksisterende linje" : id}
            </Link>
          ))}
        </span>
      )}
    </>
  );
}

function Title({ item, ctx, children }: { item: FeedItem; ctx: CardContext; children: ReactNode }) {
  const select = primaryElement(item, ctx.index);
  return (
    <h3 className={styles.title}>
      <Link href={href3d(ctx.runId, item.round, select)} title="Åbn runden i 3D">
        {children}
        <ArrowUpRight size={13} strokeWidth={1.25} aria-hidden />
      </Link>
    </h3>
  );
}

function Choices({ entry, language }: { entry: DecisionEntry | RejectionEntry; language: string }) {
  const key = entry.key_assumption;
  return (
    <>
      {key && (
        <div className={styles.detailBlock}>
          <span className="label">Hviler på</span>
          <dl className={styles.assumption}>
            <dt>Antagelse</dt>
            <dd>
              <T t={key.assumption} language={language} />
            </dd>
            <dt>Ville vælge anderledes, hvis</dt>
            <dd>
              <T t={key.would_change_if} language={language} />
            </dd>
          </dl>
        </div>
      )}
      {entry.alternatives.length > 0 && (
        <div className={styles.detailBlock}>
          <span className="label">Fravalgt</span>
          <ul className={styles.alternatives}>
            {entry.alternatives.map((a, i) => (
              <li key={i}>
                <strong>
                  <T t={a.option} language={language} />
                </strong>
                {" – "}
                <T t={a.why_not} language={language} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

function Details({ entry, ctx }: { entry: DecisionEntry | RejectionEntry; ctx: CardContext }) {
  const figures = payloadFigures(entry.payload);
  const controller = "controller" in entry ? entry.controller : null;
  const proposal = "proposal" in entry ? entry.proposal : null;
  return (
    <>
      {controller && (
        <div className={styles.detailBlock}>
          <span className="label">Controlleren</span>
          <p>
            <span className={styles.verdict}>{controller.approve ? "Godkendt" : "Afvist"}: </span>
            <T t={controller.reason} language={ctx.language} />
          </p>
        </div>
      )}
      {entry.steering && (
        <div className={styles.detailBlock}>
          <span className="label">Styregruppen</span>
          <p>
            <span className={styles.verdict}>{capitalize(steeringVerdict(entry.steering))}: </span>
            {entry.steering.reason || "–"}
          </p>
        </div>
      )}
      {proposal && (
        <div className={styles.detailBlock}>
          <span className="label">Forslaget</span>
          <p>
            <span lang="en">{proposal.rationale}</span>
          </p>
          <ul className={styles.alternatives}>
            {proposal.decisions.map((d, i) => (
              <li key={i}>{whatText(typeof d.action === "string" ? d.action : null, d, ctx.manifest)}</li>
            ))}
          </ul>
          {proposal.est_cost_eur !== null && (
            <p className="mono">anslået {eur(proposal.est_cost_eur)} EUR</p>
          )}
        </div>
      )}
      {figures.length > 0 && (
        <div className={styles.detailBlock}>
          <span className="label">Tal i beslutningen</span>
          <div>
            {figures.map((f, i) => (
              <FigureRow
                key={`${f.key}-${i}`}
                label={f.label}
                figure={f.figure}
                unit={f.unit}
                digits={2}
                format={f.key.endsWith("_eur") || f.key.endsWith("eur_per_year") ? eur : undefined}
              />
            ))}
          </div>
        </div>
      )}
      {"detail" in entry && entry.detail && <p className={styles.simDetail}>Simulatoren: {entry.detail}</p>}
    </>
  );
}

/** A decision, or a rejected one (the same card, quieter, with who rejected it and why). */
export function DecisionCard({
  item,
  ctx,
}: {
  item: Extract<FeedItem, { kind: "decision" | "rejection" }>;
  ctx: CardContext;
}) {
  const entry = item.entry;
  const rejected = item.kind === "rejection";
  const rejection = rejected ? (item.entry as RejectionEntry) : null;
  const title = rejection?.proposal
    ? rejection.proposal.title
    : entry.action
      ? whatText(entry.action, entry.payload, ctx.manifest)
      : `Forslag ${entry.proposed_by.join(", ")}`;
  const hasChoices = entry.alternatives.length > 0 || entry.key_assumption !== null;
  return (
    <article
      id={item.key}
      className={styles.card}
      data-rejected={rejected || undefined}
      data-focus={ctx.focus === item.key || undefined}
    >
      <div className={styles.kicker}>
        <span className={styles.kind}>
          {(entry.action && ACTION_LABEL[entry.action]) ?? (rejection?.by === "project_manager" ? "Forslag" : "Beslutning")}
          {rejected && " · afvist"}
        </span>
        <Price figure={entry.price} label={entry.action === "add_machine_spec" ? "Specifikationens pris" : "Pris"} />
      </div>
      <Title item={item} ctx={ctx}>
        {rejection?.proposal ? <span lang="en">{title}</span> : title}
      </Title>
      <div className={styles.meta}>
        <Who refs={entry.proposed_by} />
        <Chips item={item} ctx={ctx} />
      </div>
      {rejection ? (
        <p className={styles.rejectedBy}>
          Afvist af {REJECTED_BY[rejection.by]}: <T t={rejection.reason} language={ctx.language} />
        </p>
      ) : (
        <p className={styles.body} data-clamp>
          <T t={(entry as DecisionEntry).rationale} language={ctx.language} />
        </p>
      )}
      <Folds
        parts={[
          ...(hasChoices
            ? [{ label: "Alternativer og antagelse", body: <Choices entry={entry} language={ctx.language} /> }]
            : []),
          { label: "Detaljer", body: <Details entry={entry} ctx={ctx} /> },
        ]}
      />
    </article>
  );
}

/** A disagreement as a small debate: the parties' arguments, the winner and why. */
export function DebateCard({
  item,
  ctx,
}: {
  item: Extract<FeedItem, { kind: "debate" }>;
  ctx: CardContext;
}) {
  const d: DisagreementEntry = item.entry;
  const [open, setOpen] = useState<number | null>(null);
  return (
    <article id={item.key} className={styles.card} data-focus={ctx.focus === item.key || undefined}>
      <div className={styles.kicker}>
        <span className={styles.kind}>Uenighed</span>
      </div>
      <h3 className={styles.title}>
        <T t={d.topic} language={ctx.language} />
      </h3>
      <div className={styles.parties}>
        {d.positions.map((p, i) => {
          const winner = d.winner === p.agent;
          return (
            <button
              key={`${p.agent}-${i}`}
              className={styles.party}
              data-winner={winner || undefined}
              aria-expanded={open === i}
              onClick={() => setOpen(open === i ? null : i)}
            >
              <span className={styles.partyAgent}>{p.agent}</span>
              <span className={styles.partyArg} data-clamp={open !== i || undefined}>
                <T t={p.position} language={ctx.language} />
              </span>
              {winner ? (
                <span className={styles.won}>
                  <Check size={11} strokeWidth={1.5} /> vandt
                </span>
              ) : (
                <span />
              )}
            </button>
          );
        })}
      </div>
      <p className={styles.outcome}>
        <span className={styles.outcomeLabel}>Udfald: </span>
        <T t={d.outcome} language={ctx.language} />
      </p>
      <p className={styles.body}>
        <T t={d.why} language={ctx.language} />
      </p>
      <div className={styles.meta}>
        <Chips item={item} ctx={ctx} />
      </div>
    </article>
  );
}

const REVIEW: [keyof ReviewEntry, string][] = [
  ["expected", "Forventede"],
  ["happened", "Skete"],
  ["assumptions", "Antagelser"],
  ["adjust", "Justering"],
];

/** The project manager's look back on last round's decisions (first in its round). */
export function ReviewCard({
  item,
  ctx,
}: {
  item: Extract<FeedItem, { kind: "review" }>;
  ctx: CardContext;
}) {
  return (
    <article id={item.key} className={styles.card} data-focus={ctx.focus === item.key || undefined}>
      <div className={styles.kicker}>
        <span className={styles.kind}>Tilbageblik på runde {item.round - 1}</span>
      </div>
      <dl className={styles.review}>
        {REVIEW.map(([key, label]) =>
          item.review[key].original ? (
            <div key={key} style={{ display: "contents" }}>
              <dt>{label}</dt>
              <dd>
                <T t={item.review[key]} language={ctx.language} />
              </dd>
            </div>
          ) : null,
        )}
      </dl>
    </article>
  );
}

const RETRO: [keyof Pick<RetroEntry, "went_well" | "do_differently" | "learned">, string][] = [
  ["went_well", "Gik godt"],
  ["do_differently", "Ville gøre anderledes"],
  ["learned", "Lært om fabrikken"],
];

/** A campaign retro: a special card in its round. */
export function RetroCard({
  item,
  ctx,
}: {
  item: Extract<FeedItem, { kind: "retro" }>;
  ctx: CardContext;
}) {
  const r = item.retro;
  return (
    <article
      id={item.key}
      className={`${styles.card} ${styles.retro}`}
      data-focus={ctx.focus === item.key || undefined}
    >
      <div className={styles.kicker}>
        <span className={styles.kind}>Kampagne-retro · projektlederen</span>
      </div>
      <h3 className={styles.retroTitle}>Kampagne {r.campaign} gjort op</h3>
      <div className={styles.retroColumns}>
        {RETRO.map(([key, label]) => (
          <section key={key}>
            <h4>{label}</h4>
            {r[key].length ? (
              <ul>
                {r[key].map((t, i) => (
                  <li key={i}>
                    <T t={t} language={ctx.language} />
                    {retroFlag(r, key, i) && <span className={styles.flag}> {retroFlag(r, key, i)}</span>}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">–</p>
            )}
          </section>
        ))}
      </div>
    </article>
  );
}

/** An order the controller rejected at no slack, and the steering committee's answer. */
export function SteeringCard({
  item,
  ctx,
}: {
  item: Extract<FeedItem, { kind: "steering" }>;
  ctx: CardContext;
}) {
  const s: SteeringEntry = item.entry;
  const action = typeof s.payload.action === "string" ? s.payload.action : null;
  const slack = s.deadline?.slack;
  return (
    <article id={item.key} className={styles.card} data-focus={ctx.focus === item.key || undefined}>
      <div className={styles.kicker}>
        <span className={styles.kind}>Styregruppen</span>
        {s.commitment_eur !== null && <span className={styles.price}>{eur(s.commitment_eur)} EUR</span>}
      </div>
      <Title item={item} ctx={ctx}>
        {action ? whatText(action, s.payload, ctx.manifest) : (s.key ?? "Bestilling")}
      </Title>
      <div className={styles.detailBlock}>
        <p className={styles.body}>
          <span className={styles.verdict}>Projektlederen: </span>
          <T t={s.project_manager} language={ctx.language} />
        </p>
        <p className={styles.body}>
          <span className={styles.verdict}>Controlleren: </span>
          <T t={s.controller} language={ctx.language} />
        </p>
      </div>
      <p className={styles.outcome}>
        <span className={styles.outcomeLabel}>Styregruppen: </span>
        {steeringVerdict(s)}
        {s.reason && ` – ${s.reason}`}
      </p>
      {typeof slack === "number" && (
        <div className={styles.meta}>
          <span className="mono">luft {num(slack)} runde{slack === 1 ? "" : "r"}</span>
        </div>
      )}
    </article>
  );
}

export function Card({ item, ctx }: { item: FeedItem; ctx: CardContext }) {
  switch (item.kind) {
    case "decision":
    case "rejection":
      return <DecisionCard item={item} ctx={ctx} />;
    case "debate":
      return <DebateCard item={item} ctx={ctx} />;
    case "review":
      return <ReviewCard item={item} ctx={ctx} />;
    case "retro":
      return <RetroCard item={item} ctx={ctx} />;
    case "steering":
      return <SteeringCard item={item} ctx={ctx} />;
  }
}
