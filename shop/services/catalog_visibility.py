from collections import defaultdict

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.db.models.functions import Now

from shop.catalog_cache import invalidate_catalog_cache
from shop.models import Group, Product
from shop.services.catalog_ranking import ranked


def _has_visible_products():
    return Exists(Product.objects.visible().filter(group_id=OuterRef("pk")))


def public_groups():
    return Group.objects.filter(pk__in=[node.pk for node in public_group_tree_nodes()])


def group_branch_ids(*, ids=(), slugs=(), nodes=None):
    children = defaultdict(list)
    pending = list(ids)
    if nodes is None:
        nodes = Group.objects.only("id", "parent_id", "slug")
    for group in nodes:
        children[group.parent_id].append(group.pk)
        if group.slug in slugs:
            pending.append(group.pk)
    result = set()
    while pending:
        pk = pending.pop()
        if pk not in result:
            result.add(pk)
            pending.extend(children[pk])
    return result


def public_group_tree_nodes():
    # Keep the path to a visible subgroup, even if its parent has no products of its own.
    groups = ranked(Group.objects.annotate(has_products=_has_visible_products()))
    parents = {group.pk: group.parent_id for group in groups}
    keep = set()
    for group in groups:
        if group.has_products:
            current = group.pk
            while current is not None and current not in keep:
                keep.add(current)
                current = parents.get(current)
    return [group for group in groups if group.pk in keep]


def set_catalog_visibility(queryset, *, hidden):
    with transaction.atomic(using=queryset.db):
        changed = list(queryset.select_for_update().exclude(is_hidden=hidden).only("id", "name"))
        if changed:
            queryset.model.objects.using(queryset.db).filter(pk__in=[obj.pk for obj in changed]).update(
                is_hidden=hidden, content_updated_at=Now(),
            )
            invalidate_catalog_cache(using=queryset.db)
        return changed
