import type { Profile } from "../api/client";
import { EDUCATION } from "../lib/dictionaries";
import { longTenure, shortTenure } from "../lib/format";

/** What the parser took from the resume. */
export function ProfileCard({ profile }: { profile: Profile }) {
  const roles = profile.roles ?? [];
  const skills = profile.hard_skills ?? [];
  const soft = profile.soft_skills ?? [];
  const education = profile.education ?? [];
  const total = profile.total_experience_months;
  return (
    <section className="profile">
      <h2>{profile.headline ? `Що система взяла з резюме: ${profile.headline}` : "Що система взяла з резюме"}</h2>
      <div className="profile-grid">
        <div>
          <h3>{total ? `Досвід: ${longTenure(total)}` : "Досвід"}</h3>
          {roles.length ? (
            <ul className="roles">
              {roles.map((role, index) => (
                <li key={index}>
                  <span>{role.title}</span>
                  <span>{role.duration_months == null ? "тривалість невідома" : shortTenure(role.duration_months)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p>Посад не знайдено</p>
          )}
        </div>
        <div className="profile-side">
          <div>
            <h3>Навички</h3>
            {skills.length ? (
              <ul className="chips">{skills.map((skill) => <li key={skill}>{skill}</li>)}</ul>
            ) : (
              <p>Не знайдено</p>
            )}
          </div>
          {soft.length > 0 && (
            <div>
              <h3>Особисті якості</h3>
              <p>{soft.map((item) => item.skill).join(", ")}</p>
            </div>
          )}
          {education.length > 0 && (
            <div>
              <h3>Освіта</h3>
              {education.map((item, index) => (
                <p key={index}>{[EDUCATION[item.level] ?? "Освіта", item.field].filter(Boolean).join(", ")}</p>
              ))}
            </div>
          )}
        </div>
      </div>
      <p className="hint not-kept">Ім'я, контакти й назви роботодавців у профіль не потрапляють.</p>
    </section>
  );
}
