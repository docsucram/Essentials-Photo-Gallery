import { defineCollection } from 'astro:content';
import { glob } from 'astro/loaders';
import { z } from 'astro/zod';

const blog = defineCollection({
  loader: glob({ pattern: '**/*.md', base: './src/content/blog' }),
  schema: z.object({
    title: z.string(),
    description: z.string(),
    category: z.enum(['Story', 'Guide', 'Explainer', 'Migration', 'Comparison']),
    order: z.number().int(),
    published: z.boolean().default(true),
    draft: z.boolean().default(false),
    ogImage: z.string().optional(),
    coverImage: z.string().optional(),
    coverAlt: z.string().optional(),
    coverPosition: z.string().default('center'),
    featured: z.boolean().default(false),
  }),
});

export const collections = { blog };
