import type { Metadata } from 'next';
import Image from 'next/image';
import Link from 'next/link';
import { Fragment } from 'react';
import { notFound } from 'next/navigation';
import { MDXRemote } from 'next-mdx-remote/rsc';
import remarkGfm from 'remark-gfm';
import { mdxComponents } from '../../../lib/mdx-components';
import {
  getAllArticles,
  getFAQBySlug,
  headingIdsForParts,
  getMDXDataBySlug,
  isDraft,
} from '../../../lib/mdx';
import { rehypeHeadingIds } from '../../../lib/rehype-heading-ids';
import { buildTableOfContents } from '../../../lib/toc';
import { articleDisplayImage } from '../../../lib/article-image';
import PhotoCredit from '../../../components/media/PhotoCredit';
import {
  activeProgramsForArticle,
  comparisonBannerText,
  disclosureKind,
} from '../../../lib/affiliates';
import { formatArticleDate } from '../../../lib/blog-listing';
import { COVER_HEIGHT, COVER_WIDTH } from '../../../lib/cover';
import { getSiteName, getSiteUrl } from '../../../lib/site';
import {
  resolveCTAConfig,
  shouldShowAffiliateDisclosure,
} from '../../../lib/cta_injector';
import {
  buildArticleSchema,
  buildBreadcrumbSchema,
  buildFaqSchema,
} from '../../../lib/schema_builder';
import Breadcrumb from '../../../components/Breadcrumb';
import AffiliateCTA from '../../../components/AffiliateCTA';
import AffiliateDisclosureNote from '../../../components/AffiliateDisclosureNote';
import NewsletterCTA from '../../../components/NewsletterCTA';
import TableOfContents from '../../../components/TableOfContents';
import YouTubeEmbed from '../../../components/YouTubeEmbed';

const SITE_URL = getSiteUrl();

function mdxOptionsFor(ids: string[]) {
  return {
    mdxOptions: {
      remarkPlugins: [remarkGfm],
      rehypePlugins: [rehypeHeadingIds(ids)],
    },
  };
}

export async function generateStaticParams() {
  const articles = await getAllArticles();
  return articles.map((article) => ({
    category: article.frontmatter.category,
    slug: article.frontmatter.slug,
  }));
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ category: string; slug: string }>;
}): Promise<Metadata> {
  const { category, slug } = await params;
  const article = await getMDXDataBySlug(category, slug);
  const siteName = getSiteName();

  if (!article) return { title: siteName };

  const { title, description } = article.frontmatter;
  const canonical = `${SITE_URL}/${category}/${slug}/`;
  const draft = isDraft(article.frontmatter);
  const image = articleDisplayImage(article.frontmatter);

  return {
    title: `${title} | ${siteName}`,
    description,
    robots: draft ? { index: false, follow: false } : undefined,
    alternates: { canonical },
    openGraph: {
      title,
      description,
      type: 'article',
      url: canonical,
      images: [
        {
          url: image.src,
          width: COVER_WIDTH,
          height: COVER_HEIGHT,
          alt: image.alt,
        },
      ],
    },
    twitter: {
      card: 'summary_large_image',
      title,
      description,
      images: [image.src],
    },
  };
}

export default async function ArticlePage({
  params,
}: {
  params: Promise<{ category: string; slug: string }>;
}) {
  const { category, slug } = await params;
  const article = await getMDXDataBySlug(category, slug);

  if (!article) notFound();

  const faqData = await getFAQBySlug(slug);
  const ctaConfig = resolveCTAConfig(
    slug,
    article.frontmatter.affiliate_partner,
  );
  const showAffiliateDisclosure = shouldShowAffiliateDisclosure(
    ctaConfig,
    article.content,
  );
  const monetized = disclosureKind(
    activeProgramsForArticle(
      article.frontmatter.affiliate_partner,
      article.content,
    ),
  );
  const cover = articleDisplayImage(article.frontmatter);
  const { contentParts } = article;
  const toc = buildTableOfContents(article.content);
  const partHeadingIds = headingIdsForParts(contentParts);
  const articleSchema = buildArticleSchema(article.frontmatter, SITE_URL);
  const breadcrumbSchema = buildBreadcrumbSchema(
    category,
    slug,
    article.frontmatter.title,
    SITE_URL,
  );
  const faqSchema = faqData ? buildFaqSchema(faqData, SITE_URL) : null;

  return (
    <div className="layout-container py-12">
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(articleSchema) }}
      />
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(breadcrumbSchema) }}
      />
      {faqSchema && (
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(faqSchema) }}
        />
      )}

      <Breadcrumb
        category={category}
        slug={slug}
        title={article.frontmatter.title}
      />

      <div className="lg:grid lg:grid-cols-[720px_1fr] lg:gap-12 lg:items-start">
        <div className="min-w-0">
          <header className="mb-8">
            <h1 className="text-4xl md:text-5xl font-bold mb-4 leading-tight">
              {article.frontmatter.title}
            </h1>
            <div className="flex flex-wrap items-center text-sm text-secondary gap-y-2 gap-x-4">
              <Link
                href="/about"
                className="hover:text-accent transition-colors"
              >
                {article.frontmatter.author}
              </Link>
              <span className="hidden sm:inline">•</span>
              <time dateTime={article.frontmatter.published_at}>
                {formatArticleDate(article.frontmatter.published_at)}
              </time>
              {article.frontmatter.last_reviewed && (
                <>
                  <span className="hidden sm:inline">•</span>
                  <span>
                    Last reviewed: {article.frontmatter.last_reviewed}
                  </span>
                </>
              )}
            </div>
          </header>

          <figure className="mb-8">
            <div className="overflow-hidden rounded-xl border border-border bg-[#0a0a0a]">
              <div className="relative aspect-[1200/630]">
                <Image
                  src={cover.src}
                  alt={cover.alt}
                  fill
                  priority
                  sizes="(min-width: 1024px) 720px, 100vw"
                  className="object-cover"
                  unoptimized={cover.src.startsWith('/cover/')}
                />
              </div>
            </div>
            {cover.credit ? (
              <figcaption className="px-1 py-2 text-sm text-secondary">
                <PhotoCredit model={cover.credit} />
              </figcaption>
            ) : null}
          </figure>

          {showAffiliateDisclosure && monetized ? (
            <AffiliateDisclosureNote kind={monetized} />
          ) : null}

          <div className="mb-8 lg:hidden">
            <TableOfContents nodes={toc} />
          </div>

          {ctaConfig ? (
            <AffiliateCTA placement="top" {...ctaConfig} />
          ) : (
            <NewsletterCTA />
          )}

          <div className="prose max-w-none">
            <MDXRemote
              source={contentParts[0]}
              components={mdxComponents}
              options={mdxOptionsFor(partHeadingIds[0] ?? [])}
            />

            {contentParts[1] && (
              <MDXRemote
                source={contentParts[1]}
                components={mdxComponents}
                options={mdxOptionsFor(partHeadingIds[1] ?? [])}
              />
            )}

            <YouTubeEmbed />

            {contentParts.slice(2).map((part, i, arr) => (
              <Fragment key={i + 2}>
                <MDXRemote
                  source={part}
                  components={mdxComponents}
                  options={mdxOptionsFor(partHeadingIds[i + 2] ?? [])}
                />
                {i === 0 && arr.length > 1 && ctaConfig && (
                  <AffiliateCTA placement="inline" {...ctaConfig} />
                )}
              </Fragment>
            ))}
          </div>

          {ctaConfig ? (
            <AffiliateCTA placement="bottom" {...ctaConfig} />
          ) : (
            <NewsletterCTA />
          )}

          {faqData && faqData.faqs.length > 0 && (
            <section className="mt-16 border-t border-border pt-12">
              <h2 className="text-3xl font-bold mb-8 font-display">
                Frequently Asked Questions
              </h2>
              <div className="space-y-8">
                {faqData.faqs.map((faq, index) => (
                  <div
                    key={index}
                    className="bg-surface p-6 rounded-lg border border-border"
                  >
                    <h3 className="text-xl font-bold mb-2 font-display">
                      {faq.question}
                    </h3>
                    <p className="text-secondary">
                      {faq.answer || 'Answer coming soon.'}
                    </p>
                  </div>
                ))}
              </div>
            </section>
          )}

          {article.frontmatter.intent === 'comparison' && (
            <div className="fixed bottom-0 left-0 right-0 bg-background/95 backdrop-blur border-t border-border py-3 px-4 text-xs text-secondary text-center z-50">
              {comparisonBannerText(monetized)}{' '}
              <Link
                href="/affiliate-disclosure"
                className="text-accent hover:underline"
              >
                Learn more
              </Link>
            </div>
          )}
        </div>

        <aside className="mt-0 hidden min-w-0 lg:block">
          <div className="sticky top-24">
            <TableOfContents nodes={toc} />
          </div>
        </aside>
      </div>
    </div>
  );
}
