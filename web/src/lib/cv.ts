/** Words for what the CV checks find. Each key is a machine-readable reason from the API. */

export const LINE_PROBLEMS: Record<string, string> = {
  unknown_source: "It names bullets it was not given.",
  mixed_roles: "It mixes bullets of two roles.",
  verb_claims_more: "A verb in it claims more than your involvement in these bullets.",
  verb_not_allowed: "It does not open with a verb listed for your involvement, in this CV's language.",
  number_not_in_sources: "It has a number your bullets do not state.",
  name_not_in_sources: "It names something your bullets do not.",
  skill_not_on_sources: "It names a skill your bullets are not tagged with.",
  too_long: "It is too long for one line.",
  empty: "It is empty.",
};

/** The same reasons, said of a summary: its sentences rest on bullets and on the person's own words. */
export const SUMMARY_PROBLEMS: Record<string, string> = {
  unknown_source: "A sentence names bullets it was not given.",
  no_source: "A sentence rests on none of your bullets, and you have no summary of your own.",
  verb_claims_more: "A verb in it claims more than your involvement in the bullets it rests on.",
  number_not_in_sources: "It has a number neither your bullets nor your own words state.",
  name_not_in_sources: "It names something neither your bullets nor your own words do.",
  skill_not_on_sources: "It names a skill neither your bullets nor your own words show.",
  too_long: "It is longer than a summary should be.",
  empty: "It is empty.",
};

export const RENDER_PROBLEMS: Record<string, string> = {
  too_long: "Even with every line left out the CV is longer than two pages. Shorten the summary.",
  text_layer_mismatch:
    "The PDF's text did not read back exactly as printed, so an applicant-tracking system could misread it.",
  has_images: "The PDF holds an image.",
  font_missing: "The PDF was set in another font than the template's; the server is missing it.",
  renderer_unavailable: "The PDF renderer is not available on this server.",
  stalled: "The worker did not finish. Try again.",
  date_of_birth: "The header or summary gives a date of birth, which a Canadian CV leaves out.",
  age: "The header or summary gives an age, which a Canadian CV leaves out.",
  marital_status: "The header or summary gives a marital status, which a Canadian CV leaves out.",
  social_insurance_number: "The header or summary gives a social insurance number. Leave it out.",
  photo: "The header or summary mentions a photo, which a Canadian CV leaves out.",
};

export const MODEL_OUTCOMES: Record<string, string> = {
  unavailable: "The model is not set up on this instance, so every line and the summary are in your own words.",
  over_budget: "Today's model calls are used up, so every line and the summary are in your own words.",
  paused: "The owner has paused the writer, so every line and the summary are in your own words.",
  refused: "The model declined, so every line and the summary are in your own words.",
  invalid: "The model's answer could not be used, so every line and the summary are in your own words.",
  truncated: "The model's answer was cut off, so every line and the summary are in your own words.",
  error: "The model could not be reached, so every line and the summary are in your own words.",
  stalled: "The model did not answer in time, so every line and the summary are in your own words.",
};

export const LEVEL_LABELS: Record<string, string> = {
  hands_on: "Hands-on",
  led: "Led",
  supervised: "Supervised",
};

export const BUILD_STATUS: Record<string, string> = {
  drafting: "Proposing rewrites",
  review: "Waiting for your review",
  rendering: "Making the PDF",
  final: "On file",
};

export const ANSWER_KINDS: Record<string, string> = {
  salary: "Salary expectation",
  why_us: "Why this company",
  availability: "Availability",
  authorisation: "Work authorisation",
  other: "Other",
};

export const LANGUAGE_LABELS: Record<string, string> = {
  "en-CA": "English (Canada)",
  "fr-CA": "French (Canada)",
};
