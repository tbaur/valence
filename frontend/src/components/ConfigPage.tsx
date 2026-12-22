/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { CopyButton } from '@/components/CopyButton';
import { PageHead, Section } from '@/components/Layout';
import { PageState } from '@/components/PageState';
import { useResource } from '@/hooks/useResource';
import { configYaml } from '@/lib/configYaml';

export function ConfigPage() {
  const config = useResource('config');
  const scenes = useResource('scenes');
  const yaml = config.data ? configYaml(config.data) : '';
  const problems = (scenes.data ?? []).filter((scene) => !scene.healthy);

  return (
    <div className="page">
      <PageHead
        crumbs={[{ label: 'Library' }]}
        title="Config"
        sub="The config that Valence is using. To change it, edit the file and restart Valence."
        actions={
          yaml ? <CopyButton label="Copy YAML" className="btn btn-compact" text={yaml} /> : null
        }
      />
      <PageState error={config.error ?? scenes.error} hasData={config.data !== undefined}>
        <div className="columns columns-config">
          <Section
            title="Loaded config"
            hint="Comments are left out, and the order of the keys can differ from your file."
          >
            <pre className="yaml">{yaml}</pre>
          </Section>
          <div className="column">
            <Section title="Summary">
              <dl className="list settings">
                <Summary label="Groups" value={config.data?.groups.length ?? 0} />
                <Summary label="Scenes" value={config.data?.scenes.length ?? 0} />
                <Summary label="Actions" value={config.data?.actions.length ?? 0} />
                {scenes.data ? (
                  <Summary label="Scenes that need attention" value={problems.length} />
                ) : null}
              </dl>
            </Section>
            {problems.length > 0 ? (
              <Section title="Needs attention">
                <ul className="list">
                  {problems.map((scene) => (
                    <li key={scene.id} className="row">
                      <span className="row-main">
                        <span className="row-title">{scene.name}</span>
                        <span className="row-sub warn">{scene.problems.join(' ')}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              </Section>
            ) : null}
          </div>
        </div>
      </PageState>
    </div>
  );
}

function Summary({ label, value }: { label: string; value: number }) {
  return (
    <div className="row">
      <dt className="row-main row-title">{label}</dt>
      <dd className="row-end">{value}</dd>
    </div>
  );
}
