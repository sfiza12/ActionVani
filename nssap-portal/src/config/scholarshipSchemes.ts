import { EligibilityAssessment } from '../types/application';

export interface ScholarshipSchemeConfig {
  id: 'merit' | 'post-matric' | 'financial';
  code: string;
  name: string;
  shortDescription: string;
  eligibilitySummary: string;
  minPercentage: number;
  maxFamilyIncome: number;
  indicativeAnnualSupport: string;
  targetCategories: string[];
  requiredHighlights: string[];
  applicationDeadline: string;
}

export const ACADEMIC_YEAR = '2026–27';

export const SCHOLARSHIP_SCHEMES: ScholarshipSchemeConfig[] = [
  {
    id: 'merit',
    code: 'NSSAP-MERIT-2026',
    name: 'Merit-Based Student Scholarship',
    shortDescription:
      'Supports students with strong academic performance pursuing recognized undergraduate or diploma studies.',
    eligibilitySummary: 'Minimum 75% in qualifying exam · Family income up to ₹3,00,000',
    minPercentage: 75,
    maxFamilyIncome: 300000,
    indicativeAnnualSupport: '₹20,000 per academic year (Demo)',
    targetCategories: ['General', 'OBC', 'SC', 'ST', 'EWS'],
    requiredHighlights: [
      'Minimum 75% marks in qualifying examination (12th or previous exam).',
      'Total annual family income not exceeding ₹3,00,000.',
      'Enrolled in a recognized full-time course for Academic Year 2026–27.',
    ],
    applicationDeadline: '31 October 2026',
  },
  {
    id: 'post-matric',
    code: 'NSSAP-PM-2026',
    name: 'Post-Matric Education Scholarship',
    shortDescription:
      'Assists post-matric students in higher secondary, polytechnic, and college programmes with tuition and study expenses.',
    eligibilitySummary: 'Minimum 50% in qualifying exam · Family income up to ₹2,50,000',
    minPercentage: 50,
    maxFamilyIncome: 250000,
    indicativeAnnualSupport: '₹15,000 per academic year (Demo)',
    targetCategories: ['General', 'OBC', 'SC', 'ST', 'EWS'],
    requiredHighlights: [
      'Minimum 50% marks in qualifying examination.',
      'Total annual family income not exceeding ₹2,50,000.',
      'Applicable to Class 11, Class 12, diploma, and degree students.',
    ],
    applicationDeadline: '15 November 2026',
  },
  {
    id: 'financial',
    code: 'NSSAP-FIN-2026',
    name: 'Financial Assistance Scholarship',
    shortDescription:
      'Provides need-based educational assistance to students from economically weaker households.',
    eligibilitySummary: 'Minimum 45% in qualifying exam · Family income up to ₹2,00,000',
    minPercentage: 45,
    maxFamilyIncome: 200000,
    indicativeAnnualSupport: '₹18,000 per academic year (Demo)',
    targetCategories: ['General', 'OBC', 'SC', 'ST', 'EWS'],
    requiredHighlights: [
      'Minimum 45% marks in qualifying examination.',
      'Total annual family income not exceeding ₹2,00,000.',
      'Valid family income declaration details required for demonstration verification.',
    ],
    applicationDeadline: '30 November 2026',
  },
];

export function getSchemeById(schemeId: string): ScholarshipSchemeConfig | undefined {
  return SCHOLARSHIP_SCHEMES.find((scheme) => scheme.id === schemeId);
}

export function formatInr(amount: number): string {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(amount);
}

/**
 * Evaluates illustrative demonstration eligibility criteria without auto-rejecting.
 */
export function evaluateSchemeEligibility(params: {
  schemeId: string;
  qualifyingPercentage: number | null;
  annualFamilyIncome: number | null;
  category: string;
}): EligibilityAssessment {
  const scheme = getSchemeById(params.schemeId);

  if (!scheme) {
    return {
      outcome: 'potentially-eligible',
      label: 'Potentially Eligible – Select a Scheme',
      explanation:
        'Select one of the three demonstration scholarship schemes to evaluate illustrative percentage and family income criteria.',
      checks: [],
    };
  }

  const hasPercentage =
    params.qualifyingPercentage !== null && !Number.isNaN(params.qualifyingPercentage);
  const hasIncome = params.annualFamilyIncome !== null && !Number.isNaN(params.annualFamilyIncome);

  const percentagePassed = hasPercentage
    ? (params.qualifyingPercentage as number) >= scheme.minPercentage
    : false;
  const incomePassed = hasIncome
    ? (params.annualFamilyIncome as number) <= scheme.maxFamilyIncome
    : false;
  const categoryEntered = Boolean(params.category);

  const checks = [
    {
      label: `Qualifying Academic Percentage (Min ${scheme.minPercentage}%)`,
      passed: percentagePassed,
      detail: hasPercentage
        ? `Entered: ${(params.qualifyingPercentage as number).toFixed(2)}%`
        : 'Not yet entered in Academic / Current Education section',
    },
    {
      label: `Annual Family Income (Max ${formatInr(scheme.maxFamilyIncome)})`,
      passed: incomePassed,
      detail: hasIncome
        ? `Entered: ${formatInr(params.annualFamilyIncome as number)}`
        : 'Not yet entered in Personal / Family Income section',
    },
    {
      label: 'Applicant Category Verification',
      passed: categoryEntered,
      detail: categoryEntered ? `Category: ${params.category}` : 'Category not selected yet',
    },
  ];

  if (!hasPercentage || !hasIncome) {
    return {
      outcome: 'potentially-eligible',
      label: 'Potentially Eligible (Details Pending)',
      explanation:
        'Complete your academic percentage and annual family income details to view a full illustrative eligibility check. You may still continue drafting and reviewing your application.',
      checks,
    };
  }

  if (percentagePassed && incomePassed) {
    return {
      outcome: 'eligible',
      label: 'Eligible (Illustrative Criteria Met)',
      explanation: `Based on your entered percentage (${(params.qualifyingPercentage as number).toFixed(
        2
      )}%) and annual family income (${formatInr(
        params.annualFamilyIncome as number
      )}), you meet the fictional demonstration criteria for ${scheme.name}.`,
      checks,
    };
  }

  if (percentagePassed || incomePassed) {
    return {
      outcome: 'potentially-eligible',
      label: 'Potentially Eligible – Review Criteria',
      explanation: `One of the illustrative criteria for ${scheme.name} is outside the standard threshold. You are not automatically rejected; review your entered academic percentage and income details or consider another scheme.`,
      checks,
    };
  }

  return {
    outcome: 'criteria-not-met',
    label: 'Illustrative Criteria Not Met',
    explanation: `Your entered academic percentage and annual family income do not currently match the fictional threshold for ${scheme.name}. You may still review or switch schemes before proceeding.`,
    checks,
  };
}

export const INDIAN_STATES_AND_UTS: string[] = [
  'Andhra Pradesh',
  'Arunachal Pradesh',
  'Assam',
  'Bihar',
  'Chhattisgarh',
  'Delhi (NCT)',
  'Goa',
  'Gujarat',
  'Haryana',
  'Himachal Pradesh',
  'Jammu and Kashmir',
  'Jharkhand',
  'Karnataka',
  'Kerala',
  'Ladakh',
  'Madhya Pradesh',
  'Maharashtra',
  'Manipur',
  'Meghalaya',
  'Mizoram',
  'Nagaland',
  'Odisha',
  'Puducherry',
  'Punjab',
  'Rajasthan',
  'Sikkim',
  'Tamil Nadu',
  'Telangana',
  'Tripura',
  'Uttar Pradesh',
  'Uttarakhand',
  'West Bengal',
];
