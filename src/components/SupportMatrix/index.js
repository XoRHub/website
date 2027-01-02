import React from 'react';
import './styles.css';

/**
 * Tables of the Protocol support page. `data` is
 * docs/reference/_data/support-matrix.json, compiled by
 * scripts/generate-support-matrix.mjs. Every upstream string is
 * rendered as a React text node.
 */

const MARKS = {
  governed: ['Governed', 'badge--success'],
  yes: ['Yes', 'badge--primary'],
  ungoverned: ['Not governed', 'badge--warning'],
  partial: ['Partial', 'badge--warning'],
  no: ['No', 'badge--secondary'],
  na: ['N/A', 'badge--secondary'],
  unverified: ['Not verified', 'badge--secondary'],
};

/** The verdict of a cell, as a labelled badge (never colour alone). */
export function Mark({k}) {
  const [label, cls] = MARKS[k];
  return <span className={`badge ${cls}`}>{label}</span>;
}

/** A table whose columns are the protocols: guacd's grouped under one
 * header, experimental and unverified ones badged. `children` are the
 * body rows. */
export function ProtocolTable({data, first, children}) {
  return (
    <div className="spm-wrap">
      <table className="spm">
        <thead>
          <tr>
            <th rowSpan={2} scope="col">
              {first}
            </th>
            {data.groups.map((g, i) =>
              g.label ? (
                <th key={i} colSpan={g.span} scope="colgroup">
                  {g.label}
                </th>
              ) : (
                <td key={i} className="spm-nogroup" />
              ),
            )}
          </tr>
          <tr>
            {data.protocols.map((p) => (
              <th key={p.name} scope="col">
                <code>{p.name}</code>
                {p.experimental && <span className="badge badge--warning spm-flag">experimental</span>}
                {p.unverified && <span className="badge badge--warning spm-flag">not verified live</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

const NoteRefs = ({notes}) =>
  notes.map((n) => (
    <sup key={n}>
      {' '}
      <a href={`#spm-note-${n}`} aria-label={`Note ${n}`}>
        {n}
      </a>
    </sup>
  ));

/** Table 1: what the WorkspacePolicy governs, per protocol. */
export function SupportTable({data}) {
  const where = data.protocols.some((p) => p.inClusterOs !== null || p.remote !== null);
  return (
    <>
      <ProtocolTable data={data} first="Capability">
        {where && (
          <>
            <tr>
              <th scope="row">
                In-cluster workspaces
                <div className="spm-sub">
                  The template <code>os</code> values that may declare the protocol.
                </div>
              </th>
              {data.protocols.map((p) => (
                <td key={p.name}>{p.inClusterOs === null ? '' : p.inClusterOs.join(', ') || <Mark k="no" />}</td>
              ))}
            </tr>
            <tr>
              <th scope="row">
                Remote workspaces
                <div className="spm-sub">A machine outside the cluster, registered by its owner.</div>
              </th>
              {data.protocols.map((p) => (
                <td key={p.name}>{p.remote === null ? '' : <Mark k={p.remote ? 'yes' : 'no'} />}</td>
              ))}
            </tr>
          </>
        )}
        {data.rows.map((row) => (
          <tr key={row.name}>
            <th scope="row">
              {row.label}
              <div className="spm-sub">{row.description}</div>
              <div className="spm-sub">
                {row.policyField ? (
                  <>
                    Policy field: <code>{row.policyField}</code>
                  </>
                ) : (
                  'No policy field'
                )}
              </div>
            </th>
            {row.cells.map((c, i) => (
              <td key={i}>
                <Mark k={c.kind} />
                <NoteRefs notes={c.notes} />
                {c.enforcement && <div className="spm-sub">by: {c.enforcement}</div>}
                {c.ignored && <div className="spm-sub">policy not applied</div>}
              </td>
            ))}
          </tr>
        ))}
      </ProtocolTable>
      <ol className="spm-notes">
        {data.notes.map((note, i) => (
          <li key={i} id={`spm-note-${i + 1}`}>
            {note}
          </li>
        ))}
      </ol>
    </>
  );
}

/** One block per protocol; a protocol with nothing to list says so. */
function PerProtocol({data, pick, note, render}) {
  return data.protocols.map((p) => (
    <section key={p.name}>
      <p>
        <strong>
          <code>{p.name}</code>
        </strong>
        {pick(p).length === 0 && ' — none'}
        {note?.(p) && <span className="spm-sub"> — {note(p)}</span>}
      </p>
      {pick(p).length > 0 && render(p)}
    </section>
  ));
}

function RuleTable({rules, valueHead, value}) {
  return (
    <div className="spm-wrap">
      <table>
        <thead>
          <tr>
            <th scope="col">Where</th>
            <th scope="col">Setting</th>
            <th scope="col">{valueHead}</th>
            <th scope="col">Why</th>
          </tr>
        </thead>
        <tbody>
          {rules.map((r) => (
            <tr key={`${r.target}/${r.setting}`}>
              <td>{r.target}</td>
              <td>
                <code>{r.setting}</code>
              </td>
              <td>{value(r)}</td>
              <td>
                {r.reason}
                {r.condition && <div className="spm-sub">Condition: {r.condition}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Settings WaaS forces whatever the template and the policy say. */
export function PlatformRules({data}) {
  return (
    <PerProtocol
      data={data}
      pick={(p) => p.platformRules}
      render={(p) => (
        <RuleTable
          rules={p.platformRules}
          valueHead="Forced value"
          value={(r) => (r.value === null ? '—' : <code>{r.value}</code>)}
        />
      )}
    />
  );
}

/** Settings a template or a workspace may not set. */
export function RefusedSettings({data}) {
  return (
    <PerProtocol
      data={data}
      pick={(p) => p.refused}
      render={(p) => (
        <RuleTable
          rules={p.refused}
          valueHead="Values still accepted"
          value={(r) =>
            r.allowed.length === 0
              ? 'none'
              : r.allowed.map((v, i) => (
                  <React.Fragment key={i}>
                    {i > 0 && ', '}
                    <code>{v}</code>
                  </React.Fragment>
                ))
          }
        />
      )}
    />
  );
}

/** Settings a template may open to its users, by category. */
export function UserSettings({data}) {
  return (
    <PerProtocol
      data={data}
      pick={(p) => p.userSettings}
      note={(p) => p.userSettingsNote}
      render={(p) => (
        <ul>
          {p.userSettings.map(({category, settings}) => (
            <li key={category}>
              {category}:{' '}
              {settings.map((s, i) => (
                <React.Fragment key={s.name}>
                  {i > 0 && ', '}
                  <code>{s.name}</code>
                  {s.note && ` (${s.note})`}
                </React.Fragment>
              ))}
            </li>
          ))}
        </ul>
      )}
    />
  );
}
