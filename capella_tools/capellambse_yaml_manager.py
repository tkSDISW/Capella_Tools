# Copyright 2024-2026 Open Sun Power, LLC
# SPDX-License-Identifier: Apache-2.0

# Dot-files are licensed under CC0-1.0 (see full text in LICENSES/CC0-1.0.txt)

# To provide the same look and feel across platforms, this library is bundled
# with the OpenSans font (capellambse/OpenSans-Regular.ttf).
# The OpenSans font is Copyright 2020 The Open Sans Project Authors,
# licensed under OFL-1.1 (see full text in LICENSES/OFL-1.1.txt)



import yaml
from jinja2 import Environment, Template
import capellambse
import html
import json
import re
import base64

def yaml_str(value) -> str:
    r"""Emit a value as a YAML scalar that reads back as exactly itself.

    Names were emitted bare. That is fine until a model uses a character YAML
    reserves, and this model does: the PMEI convention
    (`modeling_guidelines`/NOTE-0001) names every component exchange and
    physical link `[M] ...`, `[I] ...`, `[E] ...` or `[P] ...`, and a leading
    `[` starts a flow sequence, so the parser rejects the WHOLE document. Almost
    no fabric from that model could be loaded at all
    (Fabric_MCP_Issues/LESSON-0002).

    Measured, there are three failure modes and only the first is loud:

      hard failure     [ { * ! % @ ` | > and a leading "- " or an inner ": "
      silent corruption  &x and #x read as None; "name # x" truncates to "name"
      type coercion      yes -> True, 1.5 -> float, null -> None, "" -> None

    The quiet two are the dangerous ones, and they are exactly what a
    hand-written list of unsafe characters misses. So the rule is not derived
    from the spec at all: emit the value bare, load it back, and quote it only
    if what comes back is not the identical string. PyYAML decides, which makes
    the answer correct by definition and keeps it correct when PyYAML changes.

    Quoting only when needed is deliberate (Tony, 2026-10-09): an ordinary name
    stays bare, so the fabric stays readable and a line-oriented consumer sees
    what it saw before.

    Non-strings are emitted as themselves -- a numeric property value should
    stay a number rather than become "5".
    """
    if value is None:
        return '""'
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)

    text = str(value)
    # A scalar lives on one line here, as the old replace('\n', ' ') ensured.
    text = re.sub("[" + chr(13) + chr(10) + chr(9) + "]+", " ", text)

    probe = "v: " + text
    try:
        if yaml.safe_load(probe) == {"v": text}:
            return text
    except Exception:
        pass

    return chr(34) + text.replace(chr(92), chr(92) * 2).replace(chr(34), chr(92) + chr(34)) + chr(34)


def yaml_safe(value) -> str:
    r"""Escape a value for a double-quoted YAML scalar -- and only for that.

    Replaces the `| escape | replace('\n', ' ')` that every description and text
    field used to go through. Jinja's `escape` is an HTML filter, and it was the
    wrong tool twice over:

    - It does not escape a BACKSLASH, which is the one character a double-quoted
      YAML scalar genuinely needs escaped. A description holding a Windows path,
      a regex, or a unit written m\s therefore produced a fabric that would not
      load AT ALL: the parser fails on the whole document, not on that one
      field. 32 fields were exposed to it, and nothing caught it because no
      fixture model happens to contain a backslash.
    - It escapes `&`, so text that Capella already stores as HTML came out
      escaped a second time -- `&amp;#x27;` where an apostrophe belongs, and
      `&lt;p style=&#34;` for a paragraph tag (Fabric_MCP_Issues/OBS-0017 #3
      and OBS-0019 #2, which are one defect seen from two angles).

    So: resolve the entities the model stored, once, then escape exactly what the
    scalar needs. Tags are deliberately left in place -- they are the model's own
    rich text, and stripping them is a different question, answered separately by
    `plain_text_of` for requirement text.

    One unescape, not until-stable: there is a single layer of entities here, and
    a second pass would eat a legitimately written ampersand.
    """
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = text.replace(chr(92), chr(92) * 2)
    text = text.replace(chr(34), chr(92) + chr(34))
    # What the old replace('\n', ' ') did: keep the scalar on a single line.
    return re.sub("[" + chr(13) + chr(10) + chr(9) + "]+", " ", text)


def quoted(value) -> str:
    """A value as a one-line double-quoted YAML scalar, whatever it contains.

    JSON strings are valid YAML with two exceptions handled here: an emoji
    written as a JSON surrogate pair loads as two broken characters, and
    PyYAML rejects or folds a few control and separator characters left raw.
    """
    text = json.dumps(str(value), ensure_ascii=False)
    return re.sub("[\x7f-\x9f\u2028\u2029\ufeff]",
                  lambda m: "\\u%04x" % ord(m.group()), text)


def plain_text_of(rich_text) -> str:
    """A readable shall statement from Capella's stored rich text.

    Requirements that arrive through the Siemens Teamcenter integration --
    dragged from Teamcenter and dropped into Capella, which creates the objects
    there -- store their text as HTML: `<p style="...">The canister shall
    ...</p>`, with apostrophes already held as numeric entities.

    Rendering that through the template's `| escape` filter escapes it a second
    time, which is what produced both reported symptoms from one stored value:
    `&lt;p style=&#34;` (After_Treatment_System_Notebook/Fabric_MCP_Issues/
    OBS-0019 #2) and `&amp;#x27;` where an apostrophe belongs (OBS-0017 #3).
    The filter has to stay -- it is what keeps the quoted YAML scalar valid --
    so the readable form is built here instead, from the raw value, and emitted
    without it.

    One unescape is correct and two would be wrong: working from the raw value
    there is exactly one layer of entities to resolve, and a second pass would
    corrupt any requirement whose text legitimately discusses an entity (a
    "&amp;" in a title becomes "&" once, and must not then become nothing).

    Returns a single line, safe to drop into a double-quoted YAML scalar.
    """
    if rich_text is None:
        return ""
    text = html.unescape(str(rich_text))
    # Block-level tags are sentence boundaries; without this, "...sealed.</p>
    # <p>The canister..." runs two shall statements together.
    text = re.sub(r"(?i)</(p|div|li|tr|h[1-6])\s*>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", " ", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    # Minimal escaping for a double-quoted YAML scalar. Deliberately NOT
    # jinja's `escape`: that would render an apostrophe as &#39;, reintroducing
    # an entity into the one field whose whole purpose is being readable.
    return text.replace("\\", "\\\\").replace('"', '\\"')

from pathlib import Path

# Class names for diagram objects across capellambse versions:
# "Diagram" was used in Capella 6.1 and earlier; "DRepresentationDescriptor" in 7.0.1+
DIAGRAM_CLASS_NAMES = {"Diagram", "DRepresentationDescriptor"}


_ENV = Environment()
_ENV.filters["yaml_safe"] = yaml_safe
_ENV.filters["yaml_str"] = yaml_str


def _cardinality_value(obj, attr):
    """Dereference a MultiplicityElement cardinality attribute (min_card/max_card).

    Each is a Single-wrapped Containment reference to a whole NumericValue
    object, not a plain int -- obj.min_card.value, not obj.min_card. Uses
    getattr defensively (not obj.min_card directly) for the same
    cross-capellambse-version reason already established elsewhere in this
    file (hasattr(type(obj), "related_components")-style checks): older
    installs may not expose this attribute at all.
    """
    card = getattr(obj, attr, None)
    return card.value if card is not None else None

class CapellaYAMLHandler:
    #: Optional callable: obj -> {key: {field: value}}, rendered as one compact
    #: line per key on that object's entry. Set it on an instance. A class
    #: attribute so a caller can tell whether this version supports it.
    extras = None

    def __init__(self,parser=None):
        self.file_name = None
        self.referenced_objects = []
        self.primary_objects = []
        self.parser = parser
        self.realizing_refs = False
        self.realized_refs = False
        self.yaml_content = """
---  
# YAML file for system model relationships
model:
  schema:
    primary_uuid: Unique identifier for the primary object
    ref_uuid: Unique identifier for a referenced object
  objects:
"""


    def set_realizing_refs(self, True_or_False):
        self.realizing_refs = True_or_False


    def set_realized_refs(self, True_or_False):
        self.realized_refs = True_or_False

    def _get_parent(self, obj):
        """Return the parent/owner of obj.
        capellambse renamed .owner to .parent in 7.0.1+; this helper
        supports both versions transparently.
        """
        if hasattr(obj, 'parent'):
            return obj.parent
        return obj.owner

    def _get_description(self, obj):
        """Safely retrieve obj.description.
        In capellambse 7.0.1+, accessing .description triggers image embedding
        which can raise OSError if the description contains inline base64 data
        URIs that capellambse mistakenly tries to resolve as file paths.
        """
        try:
            return obj.description
        except OSError:
            return ""

    def _safe_name(self, obj):
        """Return obj.name, suppressing capellambse FutureWarnings for
        synthetic or unnamed elements (e.g. AbstractCapabilityInclude,
        unnamed transitions). Returns None if obj has no name attribute."""
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            try:
                return obj.name
            except AttributeError:
                return None

    def generate_teamcenter_yaml_snippet(self, uuid, indent="    "):
        """
        Generate Teamcenter metadata snippet with proper YAML indentation.
    
        Args:
            uuid (str): UUID of the Capella element.
            indent (str): Indentation string (default: 4 spaces).
    
        Returns:
            str: YAML-formatted metadata string with consistent indentation.
        """
        if not self.parser:
            return ""
    
        item = self.parser.get_by_id(uuid)
        if not item:
            return ""
    
        lines = []
        if item.get("itemId"):
            # Quoted: YAML reads a bare 004254 as an octal number, 2220.
            lines.append(f"{indent}teamcenter item id: {quoted(item['itemId'])}")
        if item.get("revisionId"):
            lines.append(f"{indent}teamcenter revision id: {quoted(item['revisionId'])}")
        if item.get("url"):
            lines.append(f"{indent}teamcenter url: {quoted(item['url'])}")
    
        return "\n".join(lines)

    
    def get_yaml_content(self):
        stripped_yaml_content = "\n".join([line for line in self.yaml_content.splitlines() if line.strip()])
        """Returen the Yaml content created."""
        return stripped_yaml_content
    
    def write_output_file(self):
        """Generate a file capella_model.yaml"""
        self.file_name = "capella_model.yaml"
        # Initialize the file with a header
        stripped_yaml_content = "\n".join([line for line in self.yaml_content.splitlines() if line.strip()])
        with open(self.file_name, 'w') as f:
            f.write("# YAML file for Capella objects\n")
            f.write(stripped_yaml_content + "\n")

    def display(self):
        """Display the content of the yaml_content."""
        print(self.yaml_content)

    def get_entire_model(self, model):
     
        def add_unique_object(obj_list, new_obj):
            """
            Adds a new object to the list if not already present.
            """
              
            if  new_obj not in   obj_list:
                obj_list.append(new_obj)

        
        object_data = []
        #OA  
        phase = "Operational Analysis OA"
        for component in model.oa.all_entities:  
            add_unique_object(object_data,component)
        for obj in model.oa.all_activities:  
        
            add_unique_object(object_data, obj)
        for obj in model.oa.all_capabilities:  
        
            add_unique_object(object_data, obj)
        for obj in model.oa.all_entity_exchanges:  
        
            add_unique_object(object_data, obj)
        for obj in model.oa.all_processes:  
        
            add_unique_object(object_data, obj)
        #SA
        phase = "System Analysis SA"
        for component in model.sa.all_components: 
        
            add_unique_object(object_data, component)
        for obj in model.sa.all_capabilities:  
        
            add_unique_object(object_data, obj )
        for obj in model.sa.all_function_exchanges:  
        
            add_unique_object(object_data,obj )
        for obj in model.sa.all_functions:  
        
            add_unique_object(object_data,obj )
        for obj in model.sa.all_missions:  
        
            add_unique_object(object_data,obj )
        for obj in model.sa.all_functional_chains:  
        
            add_unique_object(object_data,obj )
        #LA
        phase = "Logical Architecture LA"
        for obj in model.la.all_capabilities:  
        
            add_unique_object(object_data, obj)
        for component in model.la.all_components:  
        
            add_unique_object(object_data, obj )
        for obj in model.la.all_functions:  
        
            add_unique_object(object_data, obj )
        for obj in model.la.all_functional_chains:  
        
            add_unique_object(object_data, obj )
        for obj in model.la.all_interfaces:  
        
            add_unique_object(object_data, obj )
        for obj in model.la.component_exchanges:  
        
            add_unique_object(object_data, obj )
        for obj in model.la.actor_exchanges:  
        
            add_unique_object(object_data, obj )
        #PA
        phase = "Physical Architecture PA"
        for component in model.pa.all_components:  
        
            add_unique_object(object_data,component )
        for obj in model.pa.all_functions:  
        
            add_unique_object(object_data,obj)
        for obj in model.pa.all_functional_chains:  
            add_unique_object(object_data,obj)
        for obj in model.pa.all_capabilities:  
            add_unique_object(object_data,obj)
        for obj in model.pa.all_component_exchanges:  
            add_unique_object(object_data,obj)
        for obj in model.pa.all_physical_exchanges:  
            add_unique_object(object_data,obj)
        for obj in model.pa.all_physical_links:  
            add_unique_object(object_data,obj)
        for obj in model.pa.all_physical_paths:  
            add_unique_object(object_data,obj)
        for obj in model.pa.all_physical_exchanges:  
            add_unique_object(object_data,obj)
        num_elements = len(object_data)

        print("Number of model objects:", num_elements)
        return object_data    
         
    def generate_yaml_referenced_objects(self):
        """generate YAML content of referenced objects."""
        for ref_obj in self.referenced_objects:
            if ref_obj not in self.primary_objects :
                self.generate_yaml(ref_obj) 

    def generate_traceability_related_objects(self, model, Tstore):
        """Add published artifacts (Pub4C) for elements already in this fabric.

        An artifact is added only when one of its links points at an object
        already selected or referenced -- so a fabric carries the requirements
        bearing on what is being analysed, not the whole published set. Pulling
        everything would be a coverage question, which the publishing tool is
        the place to answer.

        Three things are tolerated here, because this runs against whatever
        traceability file a repo happens to carry rather than a curated one
        (cousin_back_log/note-0135):

        * A link whose model element is not in THIS model. A traceability file
          written against another revision, or another model, has them. This
          used to raise out of by_uuid and lose every artifact including the
          ones that resolved fine.
        * A link whose type id matched no ownedLinkTypes entry, which _load_data
          records as link_type=None. The renderer reads link.link_type.name, so
          such a link raised at render time -- later, and further from the
          cause.
        * The same artifact linked to several selected objects. It was appended
          once per matching link and rendered once per append, so a well-linked
          requirement appeared two or three times in the YAML.
        """
        for artifact in Tstore.all_artifacts:
            for link in artifact.artifact_links:
                if link.link_type is None:
                    continue
                try:
                    model_element = model.by_uuid(link.model_element_uuid)
                except Exception:
                    continue
                if model_element in self.referenced_objects or model_element in self.primary_objects:
                    if artifact not in self.referenced_objects:
                        self.referenced_objects.append(artifact)
                    break  # one link is enough; the rest would re-add it
      
    def _track_referenced_objects(self, obj):
        """Track referenced objects to allow further expansion as primary objects."""
        if obj.__class__.__name__ ==  "LogicalComponent" or obj.__class__.__name__ ==  "SystemComponent"  :  
            for comp in obj.components:
                if comp not in self.referenced_objects:
                    self.referenced_objects.append(comp)
            for port in obj.ports:
                if port not in self.referenced_objects:
                    self.referenced_objects.append(port)
                for e in port.exchanges:
                    if e not in self.referenced_objects:
                        self.referenced_objects.append(e)
            for func in obj.allocated_functions:
                if func not in self.referenced_objects:
                    self.referenced_objects.append(func)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
                for pv in apvg.property_values:
                    if pv not in self.referenced_objects:
                        self.referenced_objects.append(pv)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for sm in obj.state_machines:
                if sm not in self.referenced_objects:
                    self.referenced_objects.append(sm)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            if self.realizing_refs:
                for rr in obj.realizing_components:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)
            if self.realized_refs:
                for rr in obj.realized_components:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)            

        if obj.__class__.__name__ ==  "Entity" :  
            for ent in obj.entities:
                if ent not in self.referenced_objects:
                    self.referenced_objects.append(ent)
            for act in obj.activities:
                if act not in self.referenced_objects:
                    self.referenced_objects.append(act)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
                for pv in apvg.property_values:
                    if pv not in self.referenced_objects:
                        self.referenced_objects.append(pv)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for sm in obj.state_machines:
                if sm not in self.referenced_objects:
                    self.referenced_objects.append(sm)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            if self.realizing_refs:
                for rr in obj.realizing_components:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)
            if self.realized_refs:
                for rr in obj.realized_components:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)        
        
        if obj.__class__.__name__  ==  "PhysicalComponent" and obj.nature  ==  "NODE":  
            for dc in getattr(obj, "deployed_components", []):  # Ensure it's iterable
                if hasattr(dc, "name") and hasattr(dc, "uuid"):  # Avoid AttributeError
                    if dc not in self.referenced_objects:
                        self.referenced_objects.append(dc)
            _comp_attr = "related_components" if hasattr(type(obj), "related_components") else "components"
            for comp in getattr(obj, _comp_attr):
                if comp not in self.referenced_objects:
                    self.referenced_objects.append(comp)
            for physical_port in obj.physical_ports:
                if physical_port not in self.referenced_objects:
                    self.referenced_objects.append(physical_port)
                for link in physical_port.links:
                    if link not in self.referenced_objects:
                        self.referenced_objects.append(link)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            if self.realized_refs:
                for rr in obj.realized_components:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)  

        if obj.__class__.__name__  ==  "PhysicalComponent" and obj.nature  ==  "BEHAVIOR":
            for dc in obj.deployed_components:
                    if dc not in self.referenced_objects:
                        self.referenced_objects.append(dc)
            _comp_attr = "related_components" if hasattr(type(obj), "related_components") else "components"
            for comp in getattr(obj, _comp_attr):
                if comp not in self.referenced_objects:
                    self.referenced_objects.append(comp)
            for port in obj.ports:
                if port not in self.referenced_objects:
                    self.referenced_objects.append(port)
                for e in port.exchanges:
                    if e not in self.referenced_objects:
                        self.referenced_objects.append(e)
            for func in obj.allocated_functions:
                if func not in self.referenced_objects:
                    self.referenced_objects.append(func)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            if self.realized_refs:
                for rr in obj.realized_components:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)  


        if obj.__class__.__name__  ==  "Requirement" :  
            for rel in obj.relations:
                    if rel not in self.referenced_objects:
                        self.referenced_objects.append(rel)
                
        if obj.__class__.__name__ ==  "LogicalFunction" or obj.__class__.__name__ ==  "SystemFunction" or obj.__class__.__name__ ==  "PhysicalFunction":
            if self._get_parent(obj) not in self.referenced_objects:
                    self.referenced_objects.append(self._get_parent(obj))
            for port in obj.inputs:
                if port not in self.referenced_objects:
                    self.referenced_objects.append(port)
                for e in port.exchanges:
                    if e not in self.referenced_objects:
                        self.referenced_objects.append(e)
            for port in obj.outputs:
                if port not in self.referenced_objects:
                    self.referenced_objects.append(port)
                for e in port.exchanges:
                    if e not in self.referenced_objects:
                        self.referenced_objects.append(e)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            if self.realizing_refs:
                for rr in obj.realizing_functions:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)
            if self.realized_refs:
                for rr in obj.realized_functions:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr) 


        if obj.__class__.__name__ ==  "OperationalActivity" :
            if self._get_parent(obj) not in self.referenced_objects:
                    self.referenced_objects.append(self._get_parent(obj))
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for ain in obj.inputs:
                if ain not in self.referenced_objects:
                    self.referenced_objects.append(ain)
            for out in obj.outputs:
                if out not in self.referenced_objects:
                    self.referenced_objects.append(out)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            if self.realizing_refs:
                for rr in obj.realizing_system_functions:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)


        if obj.__class__.__name__ ==  "OperationalCapability" :  
            for this_obj in obj.includes:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj.target)
            for this_obj in obj.extends:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj.target)
            for this_obj in obj.involved_entities:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj)
            for this_obj in obj.involved_activities:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj)
            for this_obj in obj.involved_processes:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj)         
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            if self.realizing_refs:
                for rr in obj.realizing_capabilities:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)


        if obj.__class__.__name__ ==  "Capability"  :  
            for this_obj in obj.includes:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj.target)
            for this_obj in obj.extends:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj.target)
            for this_obj in obj.involved_components:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj)
            for this_obj in obj.involved_functions:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj)
            for this_obj in obj.involved_chains:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj)         
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)

        if obj.__class__.__name__ == "CapabilityRealization" :  

            for this_obj in obj.involved_components:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj)
            for this_obj in obj.involved_functions:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj)
            for this_obj in obj.involved_chains:
                if this_obj not in self.referenced_objects:
                    self.referenced_objects.append(this_obj)         
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)

        if  obj.__class__.__name__ ==  "OperationalProcess" :  
            for inv in obj.involved:
                if inv not in self.referenced_objects:
                    self.referenced_objects.append(inv)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            if self.realizing_refs:
                for rr in obj.realizing_chains:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)
            if self.realized_refs:
                for rr in obj.realized_chains:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr) 

        if obj.__class__.__name__ ==  "FunctionalChain"  :  
            for inv in obj.involved:
                if inv not in self.referenced_objects:
                    self.referenced_objects.append(inv)
            for inv in obj.involved_chains:
                if inv not in self.referenced_objects:
                    self.referenced_objects.append(inv)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            if self.realizing_refs:
                for rr in obj.realizing_chains:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)
            if self.realized_refs:
                for rr in obj.realized_chains:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr) 

        if obj.__class__.__name__ ==  "StateTransition" :
            _eff_attr = "effect" if hasattr(type(obj), "effect") else "effects"
            for eff in getattr(obj, _eff_attr):
                if eff not in self.referenced_objects:
                    self.referenced_objects.append(eff)
            for t in obj.triggers:
                if t not in self.referenced_objects:
                    self.referenced_objects.append(t)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)

        if obj.__class__.__name__ ==  "State" : 
            for og in obj.outgoing_transitions:
                if og not in self.referenced_objects:
                    self.referenced_objects.append(og)
            for inc in obj.incoming_transitions:
                if inc not in self.referenced_objects:
                    self.referenced_objects.append(inc)
            for da in obj.do_activity:
                if da not in self.referenced_objects:
                    self.referenced_objects.append(da)
            _entry_attr = "entry" if hasattr(type(obj), "entry") else "entries"
            for en in getattr(obj, _entry_attr):
                if en not in self.referenced_objects:
                    self.referenced_objects.append(en)
            _exit_attr = "exit" if hasattr(type(obj), "exit") else "exits"
            for ex in getattr(obj, _exit_attr):
                if ex not in self.referenced_objects:
                    self.referenced_objects.append(ex)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
        if obj.__class__.__name__ ==  "InitialPseudoState" :  
            for og in obj.outgoing_transitions:
                if og not in self.referenced_objects:
                    self.referenced_objects.append(og)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)  
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
        
        if obj.__class__.__name__ ==  "StateMachine" :  
            for region in obj.regions:
                for state in region.states:
                    if state not in self.referenced_objects:
                        self.referenced_objects.append(state)
                for transition in region.transitions:
                    if transition not in self.referenced_objects:
                        self.referenced_objects.append(transition)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con) 
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)

        if obj.__class__.__name__ ==  "PropertyValueGroup" :  
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con) 
            for pvg in obj.property_value_groups:
                if pvg not in self.referenced_objects:
                    self.referenced_objects.append(pvg)
            for pv in obj.property_values:
                if pv not in self.referenced_objects:
                    self.referenced_objects.append(pv)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)

        if obj.__class__.__name__ ==  "FunctionalExchange" :
            _ei_attr = "exchanged_items" if hasattr(type(obj), "exchanged_items") else "exchange_items"
            for ei in getattr(obj, _ei_attr):
                if ei not in self.referenced_objects:
                    self.referenced_objects.append(ei)
            #for fc in obj.involving_functional_chains:
            #    if fc not in self.referenced_objects:
            #        self.referenced_objects.append(fc)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con) 
            for pvg in obj.property_value_groups:
                if pvg not in self.referenced_objects:
                    self.referenced_objects.append(pvg)
            for pv in obj.property_values:
                if pv not in self.referenced_objects:
                    self.referenced_objects.append(pv)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            if self.realizing_refs:
                for rr in obj.realizing_functional_exchanges:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)
            if self.realized_refs:
                for rr in obj.realized_functional_exchanges:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr) 

        if obj.__class__.__name__ ==  "Interaction" :
            for ei in obj.exchange_items:
                if ei not in self.referenced_objects:
                    self.referenced_objects.append(ei)
            #for op in obj.involving_operational_processes:
            #    if op not in self.referenced_objects:
            #        self.referenced_objects.append(op)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con) 
            for pvg in obj.property_value_groups:
                if pvg not in self.referenced_objects:
                    self.referenced_objects.append(pvg)
            for pv in obj.property_values:
                if pv not in self.referenced_objects:
                    self.referenced_objects.append(pv)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
        if obj.__class__.__name__ ==  "PhysicalLink" :
            #print(obj)
            _exc_attr = "allocated_component_exchanges" if hasattr(type(obj), "allocated_component_exchanges") else "exchanges"
            for exc in getattr(obj, _exc_attr):
                if exc not in self.referenced_objects:
                    self.referenced_objects.append(exc)
             # Only attempt to access `physical_paths` if the object has that attribute
            if hasattr(obj, "physical_paths"):
                for ppath in obj.physical_paths:
                    if ppath not in self.referenced_objects:
                        self.referenced_objects.append(ppath)          
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con) 
            for pvg in obj.property_value_groups:
                if pvg not in self.referenced_objects:
                    self.referenced_objects.append(pvg)
            for pv in obj.property_values:
                if pv not in self.referenced_objects:
                    self.referenced_objects.append(pv)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)

        if obj.__class__.__name__ ==  "PhysicalPath" :
            for inv in obj.involved_items:
                if inv not in self.referenced_objects:
                    self.referenced_objects.append(inv)
            _exc_attr = "allocated_component_exchanges" if hasattr(type(obj), "allocated_component_exchanges") else "exchanges"
            for exc in getattr(obj, _exc_attr):
                if exc not in self.referenced_objects:
                    self.referenced_objects.append(exc)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con) 
            for pvg in obj.property_value_groups:
                if pvg not in self.referenced_objects:
                    self.referenced_objects.append(pvg)
            for pv in obj.property_values:
                if pv not in self.referenced_objects:
                    self.referenced_objects.append(pv)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)                        
               
        if obj.__class__.__name__ ==  "ComponentExchange" :
            for ei in obj.exchange_items:
                if ei not in self.referenced_objects:
                    self.referenced_objects.append(ei)
            for afe in obj.allocated_functional_exchanges:
                if afe not in self.referenced_objects:
                    self.referenced_objects.append(afe)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con) 
            for pvg in obj.property_value_groups:
                if pvg not in self.referenced_objects:
                    self.referenced_objects.append(pvg)
            for pv in obj.property_values:
                if pv not in self.referenced_objects:
                    self.referenced_objects.append(pv)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            if self.realizing_refs:
                for rr in obj.realizing_component_exchanges:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr)
            if self.realized_refs:
                for rr in obj.realized_component_exchanges:
                    if rr not in self.referenced_objects:
                        self.referenced_objects.append(rr) 
                    
        if obj.__class__.__name__ ==  "ExchangeItem" :
            for e in obj.elements:
                if e not in self.referenced_objects:
                    self.referenced_objects.append(e)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con) 
            for pvg in obj.property_value_groups:
                if pvg not in self.referenced_objects:
                    self.referenced_objects.append(pvg)
            for pv in obj.property_values:
                if pv not in self.referenced_objects:
                    self.referenced_objects.append(pv)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
                    
        if obj.__class__.__name__ ==  "ExchangeItemElement" :
            _type_attr = "type" if hasattr(type(obj), "type") else "abstract_type"
            _obj_type = getattr(obj, _type_attr)
            if _obj_type not in self.referenced_objects:
                self.referenced_objects.append(_obj_type)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con) 
            for pvg in obj.property_value_groups:
                if pvg not in self.referenced_objects:
                    self.referenced_objects.append(pvg)
            for pv in obj.property_values:
                if pv not in self.referenced_objects:
                    self.referenced_objects.append(pv)
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
            for rp in getattr(obj, "referenced_properties", []):
                if rp not in self.referenced_objects:
                    self.referenced_objects.append(rp)

        if obj.__class__.__name__ == "Class":
            for prop in getattr(obj, "owned_properties", []):
                if prop not in self.referenced_objects:
                    self.referenced_objects.append(prop)
            _super = getattr(obj, "super", None)
            if _super is not None and _super not in self.referenced_objects:
                self.referenced_objects.append(_super)
            for apvg in obj.applied_property_value_groups:
                if apvg not in self.referenced_objects:
                    self.referenced_objects.append(apvg)
            for apv in obj.applied_property_values:
                if apv not in self.referenced_objects:
                    self.referenced_objects.append(apv)
            for con in obj.constraints:
                if con not in self.referenced_objects:
                    self.referenced_objects.append(con)

        if obj.__class__.__name__ == "Property":
            _prop_type = getattr(obj, "type", None)
            if _prop_type is not None and _prop_type not in self.referenced_objects:
                self.referenced_objects.append(_prop_type)

        if obj.__class__.__name__ == "Association":
            for end in getattr(obj, "roles", []):
                if end not in self.referenced_objects:
                    self.referenced_objects.append(end)

        if obj.__class__.__name__ in DIAGRAM_CLASS_NAMES:
            for node in obj.nodes:
                if node not in self.referenced_objects:
                    self.referenced_objects.append(node)
        if obj.__class__.__name__ ==  "Part" :
            if obj.type not in self.referenced_objects:
                self.referenced_objects.append(obj.type)
                
        if obj.__class__.__name__  ==  "FunctionInputPort" or obj.__class__.__name__  ==  "FunctionOutputPort"  or obj.__class__.__name__  ==  "PhysicalPort" or obj.__class__.__name__  ==  "ComponentPort":
            if self._get_parent(obj) not in self.referenced_objects:
                self.referenced_objects.append(self._get_parent(obj))
            for req in obj.requirements:
                if req not in self.referenced_objects:
                    self.referenced_objects.append(req)
                    
    def generate_yaml(self, obj):
        """Render one object, then any `extras` the caller supplies for it."""
        before = len(self.yaml_content)
        self._generate_yaml(obj)
        if self.extras is None or len(self.yaml_content) == before:
            return
        for key, fields in (self.extras(obj) or {}).items():
            body = ", ".join(f"{k}: {quoted(v)}" for k, v in fields.items())
            self.yaml_content += f"\n      {key}: {{{body}}}\n"

    def _generate_yaml(self, obj):
        

        
        def sanitize_description_images(html: str, img_dir: Path, prefix="img") -> str:
            """
            Extract base64-encoded images from HTML and replace them with file references.
        
            :param html: HTML content with embedded base64 images
            :param img_dir: Path to the directory where image files will be saved
            :param prefix: Filename prefix for images (default: 'img')
            :return: Sanitized HTML with image references
            """
            if html is None:
                return ""

            img_dir.mkdir(parents=True, exist_ok=True)
        
            def replacer(match):
                b64_data = match.group(1)
                img_index = len(list(img_dir.glob(f"{prefix}_*.png"))) + 1
                filename = f"{prefix}_{img_index}.png"
                filepath = img_dir / filename
        
                # Write image file
                with open(filepath, "wb") as f:
                    f.write(base64.b64decode(b64_data))
        
                return f'<img src="{filename}"'
        
            # Match and replace <img src="data:image/png;base64,...">
            pattern = r'<img\s+[^>]*src="data:image\/png;base64,([^"]+)"'
            html = re.sub(pattern, replacer, html)
        
            return html


        img_dir = Path("capella_yaml_images")

        """Generate YAML for primary objects and manage references."""

        diagram = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      nodes or element :
      {% for n in nodes %}
      - name: {{ n.name | yaml_str }}
        ref_uuid: {{ n.uuid }}
      {% endfor %}
"""   
        part = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      reference object  :
      - name: {{ type_name | yaml_str }}
        ref_uuid: {{ type_uuid }}
"""   

        port_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      parent:
        name: {{ parent_name | yaml_str }}
        ref_uuid: {{ parent_uuid }}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
       {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
      - name: {{ cons.name | yaml_str }}
        ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
       - name: {{ excs.name | yaml_str }}
        ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
"""
        
        property_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if type_name %}data_type:
       - name: {{ type_name | yaml_str }}
         ref_uuid: {{ type_uuid }}
      {% endif %}
      {% if min_card is not none %}min card: {{ min_card }}{% endif %}
      {% if max_card is not none %}max card: {{ max_card }}{% endif %}
      {% if aggregation_kind %}aggregation kind: {{ aggregation_kind | yaml_str }}{% endif %}
      {% if is_derived %}derived: {{ is_derived }}{% endif %}
      {% if is_read_only %}read only: {{ is_read_only }}{% endif %}
      {% if is_part_of_key %}part of key: {{ is_part_of_key }}{% endif %}
      {% if association_name %}association:
       - name: {{ association_name | yaml_str }}
         ref_uuid: {{ association_uuid }}
      {% endif %}

"""
        class_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if is_primitive %}primitive: {{ is_primitive }}{% endif %}
      {% if super_name %}generalizes:
       - name: {{ super_name | yaml_str }}
         ref_uuid: {{ super_uuid }}
      {% endif %}
      {% if properties %}properties:
      {% for p in properties %}
       - name: {{ p.name | yaml_str }}
         ref_uuid: {{ p.uuid }}
         {% if p.type_name %}type_name: {{ p.type_name | yaml_str }}
         type_uuid: {{ p.type_uuid }}{% endif %}
      {% endfor %}
      {% endif %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
       - name: {{ cons.name | yaml_str }}
         ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}

"""
        association_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if members %}members:
      {% for m in members %}
       - name: {{ m.name | yaml_str }}
         ref_uuid: {{ m.uuid }}
         {% if m.type_name %}connects to: {{ m.type_name | yaml_str }} ({{ m.type_uuid }}){% endif %}
      {% endfor %}
      {% endif %}

"""
        default_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
       {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
      - name: {{ cons.name | yaml_str }}
        ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
       - name: {{ excs.name | yaml_str }}
         ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
"""
        Requirement_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      text: "{{ text | yaml_safe }}"
      plain text: "{{ plain_text }}"
      long name: {{ long_name | yaml_str }}
      prefix: {{ prefix | yaml_str }}
      chapter name: {{ chapter_name | yaml_str }}
      requirement_type:
        - name:  {{ type_name | yaml_str }}
          ref_uuid: {{ type_uuid }}
      {% if relations %}relations:
      {% for rels in relations %}
       - name: {{ rels.name | yaml_str }}
         ref_uuid: {{ rels.uuid }}
      {% endfor %}
      {% endif %}
"""

        CapellaOutgoingRelation_template = """    
    - name: {{ (long_name if long_name.strip() else type_name) | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      short name: {{ name | yaml_str }}
      relation_type:
        - name: {{ type_name | yaml_str }}
          ref_uuid: {{ type_uuid }}
      source:
       - name: {{ source_name | yaml_str }}
         ref_uuid: {{ source_uuid }}
      target:
       - name: {{ target_name | yaml_str }}
         ref_uuid: {{ target_uuid }}
"""
        exchangeitem_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if elements %}elements of:
      {% for e in elements %}
       - name: {{ e.name | yaml_str }}
         ref_uuid: {{ e.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
        {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
       - name: {{ cons.name | yaml_str }} 
         ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}

"""
        exchangeitemelement_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if abstract_type_name %}abstract type:
       - name: {{ abstract_type_name | yaml_str }}
         ref_uuid: {{ abstract_type_uuid }}
      {% endif %}
      {% if kind %}kind: {{ kind | yaml_str }}{% endif %}
      {% if direction %}direction: {{ direction | yaml_str }}{% endif %}
      {% if is_composite %}composite: {{ is_composite }}{% endif %}
      {% if min_card is not none %}min card: {{ min_card }}{% endif %}
      {% if max_card is not none %}max card: {{ max_card }}{% endif %}
      {% if referenced_properties %}referenced properties:
      {% for rp in referenced_properties %}
       - name: {{ rp.name | yaml_str }}
         ref_uuid: {{ rp.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
        {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
       - name: {{ cons.name | yaml_str }} 
         ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}

"""

        
        Traceability_artifact = """
    - name: {{ name | yaml_str }}
      type: {{type}} Polarion Workitem Requirement
      primary_uuid: {{ uuid }}
      url: {{ url | yaml_str }}
      identifier: {{ identifier | yaml_str }}
      {% if artifact_links %}linked model elements:
      {% for link in artifact_links %}
       - name: {{ link.name | yaml_str }}
         ref_uuid: {{ link.model_element_uuid}}
      {% endfor %}
      {% endif %}
"""     
        state_machine_template = """
    - name: {{ name | yaml_str }}
      type: {{type}} 
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      regions:
      {% if regions %}
        {% for region in regions %}
        - name: {{ region.name | yaml_str }}
          states:
          {% if region.states %}
            {% for state in region.states %}
            - name: {{ state.name | yaml_str }}
              ref_uuid: {{ state.uuid }}
            {% endfor %}
          {% endif %}
          transitions:
          {% if region.transitions %}
            {% for transition in region.transitions %}
            - name: {{ transition.name | yaml_str }}
              ref_uuid: {{ transition.uuid }}
            {% endfor %}
          {% endif %}
        {% endfor %}
      {% endif %}

"""     
        state_template = """
    - name: {{ name | yaml_str }}
      type: {{ type }}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if outgoing_transitions %}
      outgoing transitions:
        {% for og in outgoing_transitions %}
        - name: {{ og.name | yaml_str }}
          ref_uuid: {{ og.uuid }}
        {% endfor %}
      {% endif %}
      {% if incoming_transitions %}
      incoming transitions:
        {% for inc in incoming_transitions %}
        - name: {{ inc.name | yaml_str }}
          ref_uuid: {{ inc.uuid }}
        {% endfor %}
      {% endif %}
      {% if do_activity %}
      do functions:
        {% for da in do_activity %}
        - name: {{ da.name | yaml_str }}
          ref_uuid: {{ da.uuid }}
        {% endfor %}
      {% endif %}
      {% if entries %}
      entry functions:
        {% for en in entries %}
        - name: {{ en.name | yaml_str }}
          ref_uuid: {{ en.uuid }}
        {% endfor %}
      {% endif %}
      {% if exits %}
      exits functions:
        {% for ex in exits %}
        - name: {{ ex.name | yaml_str }}
          ref_uuid: {{ ex.uuid }}
        {% endfor %}
       {% endif %}
"""    
        psusdo_state_template = """
    - name: {{ name | yaml_str }}
      type: {{ type }}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if outgoing_transitions %}
      outgoing transitions:
        {% for og in outgoing_transitions %}
        - name: {{ og.name | yaml_str }}
          ref_uuid: {{ og.uuid }}
        {% endfor %}
      {% endif %}
"""   
        
        transition_template = """
    - name: {{ name | yaml_str }}
      type: {{ type }}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      guard: {{ guard | yaml_str }}
      {% if triggers %}
      triggers:
        {% for t in triggers %}
        - name: {{ t.name | yaml_str }}
          ref_uuid: {{ t.uuid }}
        {% endfor %}
      {% endif %}
      source state:
        - name: {{ source_name | yaml_str }}
          ref_uuid: {{ source_uuid }}
      destination state:
        - name: {{ destination_name | yaml_str }}
          ref_uuid: {{ destination_uuid }}
      {% if effects %}
      after functions:
        {% for ef in effects %}
        - name: {{ ef.name | yaml_str }}
          ref_uuid: {{ ef.uuid }}
        {% endfor %}
      {% endif %}
"""  
        interaction_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      source activity:
          - name: {{ source_activity | yaml_str }}
            ref_uuid: {{ source_activity_uuid }}
      target activity:
          - name: {{ target_activity | yaml_str }}
            ref_uuid: {{ target_activity_uuid }}
      {% if involving_operational_processes %}involved operational processes:
      {% for op in involving_operational_processes %}
      - name: {{ op.name | yaml_str }}
        ref_uuid: {{ op.uuid }}
        {% endfor %}
      {% endif %}
      {% if applied_property_value_groups %}applied property value groups:
        {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
        {% endfor %}
      {% endif %}
      {% if exchange_items %}allocated exchange items:
      {% for ei in exchange_items %}
       - name: {{ ei.name | yaml_str }}
         ref_uuid: {{ ei.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
       - name: {{ cons.name | yaml_str }}
         ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
       - name: {{ excs.name | yaml_str }}
         ref_uuid: {{ excs.uuid }}
       {% endfor %}
      {% endif %}
"""       
        function_exchange_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      source function or activity port:
      - name: {{ source_function | yaml_str }}
        ref_uuid: {{ source_function_uuid }}
      target function or activity port:
      - name: {{ target_function | yaml_str }}
        ref_uuid: {{ target_function_uuid }}
      {% if involving_functional_chains %}involving functional chain:
      {% for fc in involving_functional_chains %}
       - name: {{ fc.name | yaml_str }}
         ref_uuid: {{ fc.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchange_items %}allocated exchange items:
      {% for ei in exchange_items %}
      - name: {{ ei.name | yaml_str }}
        ref_uuid: {{ ei.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
      - name: {{ cons.name | yaml_str }}
        ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
       - name: {{ excs.name | yaml_str }}
         ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
      {% if realizing_functional_exchanges %}realizing functional exchanges:
      {% for rc in realizing_functional_exchanges %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}
      {% if realized_functional_exchanges %}realized functional exchanges:
      {% for rc in realized_functional_exchanges %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}  
"""

        communication_mean_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      source entity:
      - name: {{ source_entity | yaml_str }}
        ref_uuid: {{ source_entity_uuid }}
      target entity:
      - name: {{ target_entity | yaml_str }}
        ref_uuid: {{ target_entity_uuid  }}
        {% if applied_property_value_groups %}applied property value groups:
        {% for apvg in applied_property_value_groups %}
         - name: {{ apvg.name | yaml_str }}
           ref_uuid: {{ apvg.uuid }}
        {% endfor %}
        {% endif %}
      {% if allocated_exchange_items %}allocated exchange items:
      {% for ei in allocated_exchange_items %}
      - name: {{ ei.name | yaml_str }}
        ref_uuid: {{ ei.uuid }}
      {% endfor %}
      {% endif %}
      {% if allocated_interactions %}allocated interactions:
      {% for fe in allocated_interactions  %}
       - name: {{ fe.name | yaml_str }}
         ref_uuid: {{ fe.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
          ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
      - name: {{ cons.name | yaml_str }}
        ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
      - name: {{ excs.name | yaml_str }}
        ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
"""
        
        component_exchange_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      source component:
      - name: {{ source_component | yaml_str }}
        ref_uuid: {{ source_component_uuid }}
      target component:
      - name: {{ target_component | yaml_str }}
        ref_uuid: {{ target_component_uuid  }}
        {% if applied_property_value_groups %}applied property value groups:
        {% for apvg in applied_property_value_groups %}
         - name: {{ apvg.name | yaml_str }}
           ref_uuid: {{ apvg.uuid }}
        {% endfor %}
        {% endif %}
      {% if exchange_items %}allocated exchange items:
      {% for ei in exchange_items %}
      - name: {{ ei.name | yaml_str }}
        ref_uuid: {{ ei.uuid }}
      {% endfor %}
      {% endif %}
      {% if allocated_functional_exchanges %}allocated functional exchanges:
      {% for fe in allocated_functional_exchanges  %}
       - name: {{ fe.name | yaml_str }}
         ref_uuid: {{ fe.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
          ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
      - name: {{ cons.name | yaml_str }}
        ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
      - name: {{ excs.name | yaml_str }}
        ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
      {% if realizing_component_exchanges %}realizing component exchanges:
      {% for rc in realizing_component_exchanges %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}
      {% if realized_component_exchanges %}realized component exchanges:
      {% for rc in realized_component_exchanges %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}      
"""
        physical_link_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if physical_paths %}involving physical_paths:
      {% for pp in physical_paths %}
       - name: {{ pp.name | yaml_str }}
         ref_uuid: {{ pp.uuid }}
      {% endfor %}
      {% endif %}
      source component:
      - name: {{ source_component | yaml_str }}
        ref_uuid: {{ source_component_uuid }}
      target component:
      - name: {{ target_component | yaml_str }}
        ref_uuid: {{ target_component_uuid  }}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if allocated_component_exchanges  %}allocated component exchanges:
      {% for ce in allocated_component_exchanges  %}
      - name: {{ ce.name | yaml_str }}
        ref_uuid: {{ ce.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
      - name: {{ apv.name | yaml_str }}
        ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
       - name: {{ cons.name | yaml_str }}
         ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
      - name: {{ excs.name | yaml_str }}
        ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
"""

        
        op_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      involve:
      {% for inv in involved %}
      - name: {{ inv.name | yaml_str }}
        type: {{ inv.type | yaml_str }}
        ref_uuid: {{ inv.uuid }}
      {% endfor %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
      - name: {{ apv.name | yaml_str }}
        ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
      - name: {{ cons.name | yaml_str }}
        ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
      - name: {{ excs.name | yaml_str }}
        ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
      {% if realizing_chains %}realizing chains:
      {% for rc in realizing_chains %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}
      {% if realized_chains %}realized chains:
      {% for rc in realized_chains %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %} 
""" 

        fc_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      involve:
      {% for inv in involved %}
      - name: {{ inv.name | yaml_str }}
        type: {{ inv.type | yaml_str }}
        ref_uuid: {{ inv.uuid }}
      {% endfor %}
      {% if involved_chains %}involved chains:
      {% for inv in involved_chains %}
      - name: {{ inv.name | yaml_str }}
        type: {{ inv.type | yaml_str }}
        ref_uuid: {{ inv.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
      - name: {{ apv.name | yaml_str }}
        ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
      - name: {{ cons.name | yaml_str }}
        ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
      - name: {{ excs.name | yaml_str }}
        ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
      {% if realizing_chains %}realizing chains:
      {% for rc in realizing_chains %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}
      {% if realized_chains %}realized chains:
      {% for rc in realized_chains %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %} 
""" 
        physicalpath_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      involve:
      {% for inv in involved_items %}
      - name: {{ inv.name | yaml_str }}
        ref_uuid: {{ inv.uuid }}
      {% endfor %}
      {% if allocated_component_exchanges  %}allocated component exchanges:
      {% for excs in allocated_component_exchanges %}
      - name: {{ excs.name | yaml_str }}
        ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %} 
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
       - name: {{ cons.name | yaml_str }}
         ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}

""" 
        property_value_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      value :  {{ value | yaml_str }}
"""
        property_value_group_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
      - name: {{ apv.name | yaml_str }}
        ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      property value groups:
      {% for pvg in property_value_groups %}
      - name: {{ pvg.name | yaml_str }}
        ref_uuid: {{ pvg.uuid }}
      {% endfor %}
      property values:
      {% for pv in property_values %}
      - name: {{ pv.name | yaml_str }}
        ref_uuid: {{ pv.uuid }}
      {% endfor %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
      - name: {{ cons.name | yaml_str }}
        ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
        
""" 
        logical_component_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      is_human: {{ is_human }}
      is_actor: {{ is_actor }}
      components:
      {% for comp in components %}
       - name: {{ comp.name | yaml_str }}
         ref_uuid: {{ comp.uuid }}
      {% endfor %}
      functions allocated to:
      {% for func in allocated_functions %}
       - name: {{ func.name | yaml_str }}
         ref_uuid: {{ func.uuid }}
      {% endfor %}
      ports:
      {% for port in ports %}
       - name: {{ port.name | yaml_str }}
         ref_uuid: {{ port.uuid }}
         exchanges:
         {% for exchange in port.exchanges %}
          - name: {{ exchange.name | yaml_str }}
            ref_uuid:  {{ exchange.uuid }}
            source_component_name: {{ exchange.source_component | yaml_str }}
            source_component_uuid: {{ exchange.source_component_uuid }}
            target_component_name: {{ exchange.target_component | yaml_str }}
            target_component_uuid: {{ exchange.target_component_uuid }}
        {% endfor %}
      {% endfor %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
      - name: {{ apv.name | yaml_str }}
        ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
       - name: {{ cons.name | yaml_str }}
         ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
       - name: {{ excs.name | yaml_str }}
         ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
      {% if state_machines %}state machines:
      {% for sm in state_machines %}
       - name: {{ sm.name | yaml_str }}
         ref_uuid: {{ sm.uuid }}
      {% endfor %}
      {% endif %}
      {% if realizing_components %}realizing components:
      {% for rc in realizing_components %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}
      {% if realized_components %}realized components:
      {% for rc in realized_components %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}
"""

        entity_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      is_human: {{ is_human }}
      is_actor: {{ is_actor }}
      entities:
      {% for ent in entities %}
       - name: {{ ent.name | yaml_str }}
         ref_uuid: {{ ent.uuid }}
      {% endfor %}
      allocated activities:
      {% for act in activities %}
       - name: {{ act.name | yaml_str }}
         ref_uuid: {{ act.uuid }}
      {% endfor %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
      - name: {{ apv.name | yaml_str }}
        ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
      - name: {{ cons.name | yaml_str }} 
        ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
       - name: {{ excs.name | yaml_str }} 
         ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
      {% if state_machines %}state machines:
      {% for sm in state_machines %}
       - name: {{ sm.name | yaml_str }}
         ref_uuid: {{ sm.uuid }}
      {% endfor %}
      {% endif %}
      {% if realizing_components %}realizing components:
      {% for rc in realizing_components %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}
      {% if realized_components %}realized components:
      {% for rc in realized_components %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}
"""
        node_component_template = """
    - name: {{ name | yaml_str }}
      type: {{type}} Node 
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      is_human: {{ is_human }}
      is_actor: {{ is_actor }}
      components owned:
      {% for comp in components %}
       - name: {{ comp.name | yaml_str }}
         ref_uuid: {{ comp.uuid }}
      {% endfor %}
      behavior components deployed to:
      {% for dc in deployed_components %}
       - name: {{ dc.name | yaml_str }}
         ref_uuid: {{ dc.uuid }}
      {% endfor %}
      physical ports:
      {% for physical_port in physical_ports %}
       - name: {{ physical_port.name | yaml_str }}
         ref_uuid: {{ physical_port.uuid }}
         links:
         {% for link in physical_port.links %}
          - name: {{ link.name | yaml_str }}
            ref_uuid:  {{ link.uuid }}
            source_component_name: {{ link.source_component | yaml_str }}
            source_component_uuid: {{ link.source_component_uuid }}
            target_component_name: {{ link.target_component | yaml_str }}
            target_component_uuid: {{ link.target_component_uuid }}
          {% endfor %}
        {% endfor %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
       - name: {{ cons.name | yaml_str }}
         ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
       - name: {{ excs.name | yaml_str }}
         ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
      {% if realized_components %}realized components:
      {% for rc in realized_components %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}
"""

        function_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      parent:
      - name: {{ parent_name | yaml_str }}
        ref_uuid: {{parent_uuid}}
      functions owned:
      {% for func in functions %}
       - name: {{ func.name | yaml_str }}
         ref_uuid: {{ func.uuid }}
      {% endfor %}  
      inputs:
      {% for port in inputs %}
       - name: {{ port.name | yaml_str }}
         ref_uuid: {{ port.uuid }}
         exchanges:
         {% for exchange in port.exchanges %}
          - name: {{ exchange.name | yaml_str }}
            ref_uuid:  {{ exchange.uuid }}
            source_function_name: {{ exchange.source_component | yaml_str }}
            source_function_uuid: {{ exchange.source_component_uuid }}
            target_function_name: {{ exchange.target_component | yaml_str }}
            target_function_uuid: {{ exchange.target_component_uuid }}
          {% endfor %}
        {% endfor %}
      outputs:
      {% for port in outputs %}
       - name: {{ port.name | yaml_str }}
         ref_uuid: {{ port.uuid }}
         exchanges:
         {% for exchange in port.exchanges %}
          - name: {{ exchange.name | yaml_str }}
            ref_uuid:  {{ exchange.uuid }}
            source_function_name: {{ exchange.source_component | yaml_str }}
            source_function_uuid: {{ exchange.source_component_uuid }}
            target_function_name: {{ exchange.target_component | yaml_str }}
            target_function_uuid: {{ exchange.target_component_uuid }}
        {% endfor %}
      {% endfor %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
        ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
      - name: {{ cons.name | yaml_str }}
        ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
       - name: {{ excs.name | yaml_str }}         
         ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
      {% if realizing_functions %}realizing functions:
      {% for rf in realizing_functions %}
       - name: {{ rf.name | yaml_str }}
         ref_uuid: {{ rf.uuid }}
      {% endfor %}
      {% endif %}
      {% if realized_functions %}realized functions:
      {% for rf in realized_functions %}
       - name: {{ rf.name | yaml_str }}
         ref_uuid: {{ rf.uuid }}
      {% endfor %}
      {% endif %}
"""

        activity_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      parent:
       - name: {{ parent_name | yaml_str }}
         ref_uuid: {{parent_uuid}}
      activities owned:
      {% for act in activities %}
       - name: {{ act.name | yaml_str }}
         ref_uuid: {{ act.uuid }}
      {% endfor %}
      inputs to:
      {% for port in inputs %}
       - name: {{ port.name | yaml_str }}
         ref_uuid: {{ port.uuid }}
         exchanges:
         {% for exchange in port.exchanges %}
          - name: {{ exchange.name | yaml_str }}
            ref_uuid:  {{ exchange.uuid }}
            source_function_name: {{ exchange.source_component | yaml_str }}
            source_function_uuid: {{ exchange.source_component_uuid }}
            target_function_name: {{ exchange.target_component | yaml_str }}
            target_function_uuid: {{ exchange.target_component_uuid }}
         {% endfor %}
         {% endfor %}
      outputs from:
      {% for port in outputs %}
       - name: {{ port.name | yaml_str }}
         ref_uuid: {{ port.uuid }}
         exchanges:
         {% for exchange in port.exchanges %}
          - name: {{ exchange.name | yaml_str }}
            ref_uuid:  {{ exchange.uuid }}
            source_function_name: {{ exchange.source_component | yaml_str }}
            source_function_uuid: {{ exchange.source_component_uuid }}
            target_function_name: {{ exchange.target_component | yaml_str }}
            target_function_uuid: {{ exchange.target_component_uuid }}
          {% endfor %}
        {% endfor %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
       - name: {{ cons.name | yaml_str }}
         ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if exchanges %}exchanges:
      {% for excs in exchanges %}
       - name: {{ excs.name | yaml_str }}
         ref_uuid: {{ excs.uuid }}
      {% endfor %}
      {% endif %}
      {% if realizing_system_functions %}realizing system functions:
      {% for rsf in realizing_system_functions %}
       - name: {{ rsf.name | yaml_str }}
         ref_uuid: {{ rsf.uuid }}
      {% endfor %}
      {% endif %}
"""

        oc_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if includes_capabilities %}included capability:
      {% for obj in includes_capabilities %}
       - name: {{ obj.name | yaml_str }}
         ref_uuid: {{ obj.uuid }}
      {% endfor %}
      {% endif %}
      {% if extended_capabilities %}extended capability:
      {% for obj in extended_capabilities %}
       - name: {{ obj.name | yaml_str }}
         ref_uuid: {{ obj.uuid }}
      {% endfor %}
      {% endif %}
      {% if involved_activities %}involved activity:
      {% for obj in involved_activities %}
       - name: {{ obj.name | yaml_str }}
         ref_uuid: {{ obj.uuid }}
      {% endfor %}
      {% endif %}
      {% if involved_entities %}involved entity or actor:
      {% for obj in  involved_entities %}
       - name: {{ obj.name | yaml_str }}
         ref_uuid: {{ obj.uuid }}
      {% endfor %}
      {% endif %}
      {% if involved_processes %}involved operational process:
      {% for obj in involved_processes %}
       - name: {{ obj.name | yaml_str }}
         ref_uuid: {{ obj.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
       - name: {{ cons.name | yaml_str }}
         ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if realizing_capabilities %}realizing capabilities:
      {% for rc in realizing_capabilities %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}
"""

        cap_template = """
    - name: {{ name | yaml_str }}
      type: {{type}}
      primary_uuid: {{ uuid }}
      description: "{{ description | yaml_safe }}"
      {% if includes_capabilities %}included capability:
      {% for obj in includes_capabilities %}
       - name: {{ obj.name | yaml_str }}
         ref_uuid: {{ obj.uuid }}
      {% endfor %}
      {% endif %}
      {% if extended_capabilities %}extended capability:
      {% for obj in extended_capabilities %}
       - name: {{ obj.name | yaml_str }}
         ref_uuid: {{ obj.uuid }}
      {% endfor %}
      {% endif %}
      {% if involved_functions %}involved functions:
      {% for obj in involved_functions %}
       - name: {{ obj.name | yaml_str }}
         ref_uuid: {{ obj.uuid }}
      {% endfor %}
      {% endif %}
      {% if involved_components %}involved actors:
      {% for obj in  involved_components %}
       - name: {{ obj.name | yaml_str }}
         ref_uuid: {{ obj.uuid }}
      {% endfor %}
      {% endif %}
      {% if involved_chains %}involved functional chains:
      {% for obj in involved_chains %}
       - name: {{ obj.name | yaml_str }}
         ref_uuid: {{ obj.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_value_groups %}applied property value groups:
      {% for apvg in applied_property_value_groups %}
       - name: {{ apvg.name | yaml_str }}
         ref_uuid: {{ apvg.uuid }}
      {% endfor %}
      {% endif %}
      {% if applied_property_values %}applied property values:
      {% for apv in applied_property_values %}
       - name: {{ apv.name | yaml_str }}
         ref_uuid: {{ apv.uuid }}
      {% endfor %}
      {% endif %}
      {% if constraints %}constraints:
      {% for cons in constraints %}
       - name: {{ cons.name | yaml_str }}
         ref_uuid: {{ cons.uuid }}
      {% endfor %}
      {% endif %}
      {% if realizing_capabilities %}realizing capabilities:
      {% for rc in realizing_capabilities %}
       - name: {{ rc.name | yaml_str }}
         ref_uuid: {{ rc.uuid }}
      {% endfor %}
      {% endif %}
"""

        # Build the data for the YAML generation
        #print("Type:", obj.__class__.__name__)
        if obj not in self.primary_objects:
            self.primary_objects.append(obj)
        if obj.__class__.__name__ ==  "LogicalComponent" or obj.__class__.__name__ ==  "SystemComponent" :    
            data = {
                "type" : obj.__class__.__name__,
                "parent_uuid": obj.parent.uuid if obj.parent else None,
                "name": obj.name,
                "uuid" : obj.uuid,
                "is_human":obj.is_human,
                # An actor is a component with is_actor set -- capellambse has no
                # separate actor class, so without this an actor renders exactly
                # like any other component (Fabric_MCP_Issues/OBS-0009).
                "is_actor":obj.is_actor,
                "description" :self._get_description(obj),
                "components" : [{"name": c.name , "uuid": c.uuid} for c in obj.components],
                "allocated_functions": [{"name": f.name , "uuid": f.uuid} for f in obj.allocated_functions],
                "ports": [{
                    "name": p.name,
                    "uuid": p.uuid,
                    "description": self._get_description(p),
                    "exchanges": [{"name": e.name, "uuid": e.uuid, "description": self._get_description(e),"source_component": self._get_parent(e.source).name, "source_component_uuid": self._get_parent(e.source).uuid, "target_component": self._get_parent(e.target).name, "target_component_uuid": self._get_parent(e.target).uuid} for e in getattr(p, 'exchanges', [])]
                         } for p in obj.ports],
                 "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                 "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                 "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
                 "state_machines": [{"name": sm.name, "uuid": sm.uuid} for sm in obj.state_machines],
                 "realizing_components": [{"name": rc.name, "uuid": rc.uuid} for rc in obj.realizing_components] if self.realizing_refs else [],
                 "realized_components": [{"name": rc.name, "uuid": rc.uuid} for rc in obj.realized_components] if self.realized_refs else []

            }

            # Add referenced objects for expansion
            self._track_referenced_objects(obj)

            # Render the template
            template = _ENV.from_string(logical_component_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content += template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"

        # Build the data for the YAML generation
        elif obj.__class__.__name__ ==  "Entity" :    
            data = {
                "type" : obj.__class__.__name__,
                "parent_uuid": obj.parent.uuid if obj.parent else None,
                "name": obj.name,
                "uuid" : obj.uuid,
                "is_human":obj.is_human,
                "is_actor":obj.is_actor,
                "description" :self._get_description(obj),
                "entities": [{"name": ent.name , "uuid": ent.uuid} for ent in obj.entities],
                "activities": [{"name": a.name , "uuid": a.uuid} for a in obj.activities],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
                "state_machines": [{"name": sm.name, "uuid": sm.uuid} for sm in obj.state_machines],
                "realizing_components": [{"name": rc.name, "uuid": rc.uuid} for rc in obj.realizing_components] if self.realizing_refs else [],
                "realized_components": [{"name": rc.name, "uuid": rc.uuid} for rc in obj.realized_components] if self.realized_refs else []

            }
            #print(data)

            # Add referenced objects for expansion
            self._track_referenced_objects(obj)

            # Render the template
            template = _ENV.from_string(entity_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            
        # Build the data for the YAML generation      
        elif  obj.__class__.__name__ ==  "OperationalProcess":    
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "involved": [{"name": inv.name , "uuid": inv.uuid, "type": inv.__class__.__name__ } for inv in obj.involved],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
                "realizing_chains": [{"name": rf.name, "uuid": rf.uuid} for rf in obj.realizing_chains] if self.realizing_refs else [],
                "realized_chains": [{"name": rf.name, "uuid": rf.uuid} for rf in obj.realized_chains] if self.realized_refs else []
            }

            
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(op_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            
        elif obj.__class__.__name__ ==  "FunctionalChain":    
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "involved": [{"name": inv.name , "uuid": inv.uuid, "type": inv.__class__.__name__ } for inv in obj.involved],
                "involved_chains": [{"name": inv.name , "uuid": inv.uuid, "type": inv.__class__.__name__ } for inv in obj.involved_chains],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
                "realizing_chains": [{"name": rf.name, "uuid": rf.uuid} for rf in obj.realizing_chains] if self.realizing_refs else [],
                "realized_chains": [{"name": rf.name, "uuid": rf.uuid} for rf in obj.realized_chains] if self.realized_refs else []
            }

            
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(fc_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            


# Build the data for the YAML generation
        
       
        elif obj.__class__.__name__ ==  "SystemFunction" or obj.__class__.__name__ ==  "LogicalFunction" or obj.__class__.__name__ ==  "PhysicalFunction":    

            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "parent_name" :self._get_parent(obj).name if self._get_parent(obj) else None,
                "parent_uuid" :self._get_parent(obj).uuid if self._get_parent(obj) else None,
                "child_functions" :[{"name": func.name, "uuid": func.uuid} for func in obj.functions],
                "inputs": [{
                    "name": p.name,
                    "uuid": p.uuid,
                    "description": self._get_description(p),
                    "exchanges": [{"name": e.name, "uuid": e.uuid, "description":self._get_description(e), "source_component": self._get_parent(e.source).name, "source_component_uuid": self._get_parent(e.source).uuid, "target_component": self._get_parent(e.target).name, "target_component_uuid": self._get_parent(e.target).uuid} for e in getattr(p, 'exchanges', [])]
                         } for p in obj.inputs],
                "outputs": [{
                    "name": p.name,
                    "uuid": p.uuid,
                    "description": self._get_description(p),
                    "exchanges": [{"name": e.name, "uuid": e.uuid, "description":self._get_description(e), "source_component": self._get_parent(e.source).name, "source_component_uuid": self._get_parent(e.source).uuid, "target_component": self._get_parent(e.target).name, "target_component_uuid": self._get_parent(e.target).uuid} for e in getattr(p, 'exchanges', [])]
                         } for p in obj.outputs],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
                "realizing_functions": [{"name": rf.name, "uuid": rf.uuid} for rf in obj.realizing_functions] if self.realizing_refs else [],
                "realized_functions": [{"name": rf.name, "uuid": rf.uuid} for rf in obj.realized_functions] if self.realized_refs else []
            }
    
            # Add referenced objects for expansion  
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(function_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
                       
 

        elif obj.__class__.__name__ ==  "OperationalActivity" : 
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "parent_name" :self._get_parent(obj).name if self._get_parent(obj) else None,
                "parent_uuid" :self._get_parent(obj).uuid if self._get_parent(obj) else None,
                "child activities" :[{"name": func.name, "uuid": func.uuid} for func in obj.activities],
                "inputs": [{
                    "name": p.name,
                    "uuid": p.uuid,
                    "description": self._get_description(p),
                    "exchanges": [{"name": e.name, "uuid": e.uuid, "description":self._get_description(e), "source_component": self._get_parent(e.source).name, "source_component_uuid": self._get_parent(e.source).uuid, "target_component": self._get_parent(e.target).name, "target_component_uuid": self._get_parent(e.target).uuid} for e in getattr(p, 'exchanges', [])]
                         } for p in obj.inputs],
                "outputs": [{
                    "name": p.name,
                    "uuid": p.uuid,
                    "description": self._get_description(p),
                    "exchanges": [{"name": e.name, "uuid": e.uuid, "description":self._get_description(e), "source_component": self._get_parent(e.source).name, "source_component_uuid": self._get_parent(e.source).uuid, "target_component": self._get_parent(e.target).name, "target_component_uuid": self._get_parent(e.target).uuid} for e in getattr(p, 'exchanges', [])]
                         } for p in obj.outputs],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
                "realizing_system_functions": [{"name": rr.name, "uuid": rr.uuid} for rr in obj.realizing_system_functions] if self.realizing_refs else []
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(activity_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            
        
# Build the data for the YAML generation

        elif obj.__class__.__name__ ==  "OperationalCapability" : 
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "includes_capabilities" :[{"name": self._safe_name(t_obj.target), "uuid": t_obj.target.uuid} for t_obj in obj.includes],
                "extended_capabilities" :[{"name": self._safe_name(t_obj.target), "uuid": t_obj.target.uuid} for t_obj in obj.extends],
                "involved_activities" :[{"name": t_obj.name, "uuid": t_obj.uuid} for t_obj in obj.involved_activities],
                "involved_entities" :[{"name": t_obj.name, "uuid": t_obj.uuid} for t_obj in obj.involved_entities],
                "involved_processes" :[{"name": t_obj.name, "uuid": t_obj.uuid} for t_obj in obj.involved_processes],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
                "realizing_capabilities": [{"name": rc.name, "uuid": rc.uuid} for rc in obj.realizing_capabilities] if self.realizing_refs else []

                        
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(oc_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"

        elif obj.__class__.__name__ ==  "Capability" : 
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "includes_capabilities" :[{"name": self._safe_name(t_obj.target), "uuid": t_obj.target.uuid} for t_obj in obj.includes],
                "extended_capabilities" :[{"name": self._safe_name(t_obj.target), "uuid": t_obj.target.uuid} for t_obj in obj.extends],
                "involved_functions" :[{"name": t_obj.name, "uuid": t_obj.uuid} for t_obj in obj.involved_functions],
                "involved_components" :[{"name": t_obj.name, "uuid": t_obj.uuid} for t_obj in obj.involved_components],
                "involved_chains" :[{"name": t_obj.name, "uuid": t_obj.uuid} for t_obj in obj.involved_chains],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(cap_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
                        
        elif  obj.__class__.__name__ == "CapabilityRealization" : 
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "involved_functions" :[{"name": t_obj.name, "uuid": t_obj.uuid} for t_obj in obj.involved_functions],
                "involved_components" :[{"name": t_obj.name, "uuid": t_obj.uuid} for t_obj in obj.involved_components],
                "involved_chains" :[{"name": t_obj.name, "uuid": t_obj.uuid} for t_obj in obj.involved_chains],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(cap_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
                        
              
# Build the data for the YAML generation
        
        elif obj.__class__.__name__ ==  "Interaction" :
          
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "source_activity": self._get_parent(obj.source).name,
                "source_activity_uuid": self._get_parent(obj.source).uuid,
                "target_activity": self._get_parent(obj.target).name,
                "target_activity_uuid": self._get_parent(obj.target).uuid,
                "involving_ops" :[{"name": op.name, "uuid": op.uuid} for op in obj.involving_operational_processes ],
                "exchange_items": [{"name": ei.name, "uuid": ei.uuid} for ei in obj.exchange_items],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(interaction_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data) 
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            
        
        elif obj.__class__.__name__ ==  "FunctionalExchange" : 
            #print(obj)
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "source_function": obj.source.name,
                "source_function_uuid": obj.source.uuid,
                "target_function": obj.target.name , 
                "target_function_uuid": obj.target.uuid ,
                "involving_fcs" :[{"name": fc.name, "uuid": fc.uuid} for fc in obj.involving_functional_chains ],
                "exchange_items": [{"name": ei.name, "uuid": ei.uuid} for ei in getattr(obj, "exchanged_items" if hasattr(type(obj), "exchanged_items") else "exchange_items")],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
                "realizing_functional_exchanges": [{"name": rc.name, "uuid": rc.uuid} for rc in obj.realizing_functional_exchanges] if self.realizing_refs else [],
                "realized_functional_exchanges": [{"name": rc.name, "uuid": rc.uuid} for rc in obj.realized_functional_exchanges] if self.realized_refs else []
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(function_exchange_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            
        
        elif obj.__class__.__name__ ==  "ComponentExchange" : 
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "source_component": self._get_parent(obj.source).name,
                "source_component_uuid": self._get_parent(obj.source).uuid,
                "target_component": self._get_parent(obj.target).name,
                "target_component_uuid": self._get_parent(obj.target).uuid,
                "exchange_items": [{"name": ei.name, "uuid": ei.uuid} for ei in obj.exchange_items],
                "allocated_functional_exchanges": [{"name": fe.name, "uuid": fe.uuid} for fe in obj.allocated_functional_exchanges],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
                "realizing_component_exchanges": [{"name": rc.name, "uuid": rc.uuid} for rc in obj.realizing_component_exchanges] if self.realizing_refs else [],
                "realized_component_exchanges": [{"name": rc.name, "uuid": rc.uuid} for rc in obj.realized_component_exchanges] if self.realized_refs else []
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(component_exchange_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            
        elif obj.__class__.__name__ ==  "CommunicationMean" : 
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "source_entity": obj.source.name,
                "source_entity_uuid": obj.source.uuid,
                "target_entity": obj.target.name, 
                "target_entity_uuid": obj.target.uuid ,
                "allocated_exchange_items": [{"name": ei.name, "uuid": ei.uuid} for ei in (obj.convoyed_informations if hasattr(obj, "convoyed_informations") else obj.allocated_exchange_items)],
                "allocated_interactions": [{"name": self._safe_name(fe), "uuid": fe.uuid} for fe in obj.allocated_interactions],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(communication_mean_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            
        elif obj.__class__.__name__ ==  "PhysicalLink" :
            #print(obj)
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "source_component": self._get_parent(obj.source).name,
                "source_component_uuid": self._get_parent(obj.source).uuid,
                "target_component": self._get_parent(obj.target).name,
                "target_component_uuid": self._get_parent(obj.target).uuid,
                "allocated_component_exchanges": [{"name": ce.name, "uuid": ce.uuid} for ce in getattr(obj, "allocated_component_exchanges" if hasattr(type(obj), "allocated_component_exchanges") else "exchanges")],
                "physical_paths": [{"name": pp.name, "uuid": pp.uuid} for pp in obj.physical_paths],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(physical_link_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            

        elif obj.__class__.__name__ ==  "PhysicalPath" : 
            #print(obj)
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "involved_items": [{"name": inv.name , "uuid": inv.uuid} for inv in obj.involved_items],
                "allocated_component_exchanges": [{"name": ce.name, "uuid": ce.uuid} for ce in getattr(obj, "allocated_component_exchanges" if hasattr(type(obj), "allocated_component_exchanges") else "exchanges")],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(physicalpath_template)

            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            

             
        elif obj.__class__.__name__  ==  "PhysicalComponent" and obj.nature  ==  "NODE":  
                data = {
                    "type" : obj.__class__.__name__,
                    "parent_uuid": obj.parent.uuid if obj.parent else None,
                    "name": obj.name,
                    "uuid" : obj.uuid,
                    "is_human":obj.is_human,
                    "is_actor":obj.is_actor,
                    "description" :self._get_description(obj),
                    "components" : [{"name": c.name , "uuid": c.uuid} for c in getattr(obj, "related_components" if hasattr(type(obj), "related_components") else "components")],
                    "deployed_components": [
                        {"name": getattr(dc, "name", None), "uuid": getattr(dc, "uuid", None)}
                        for dc in getattr(obj, "deployed_components", [])  # Ensure it's iterable
                        if hasattr(dc, "name") and hasattr(dc, "uuid")  # Avoid AttributeError
                    ],
                    "physical_ports": [{
                        "name": p.name,
                        "uuid": p.uuid,
                        "description": self._get_description(p),
                        "links": [{"name": link.name, "uuid": link.uuid, "description": self._get_description(link),"source_component": self._get_parent(link.source).name, "source_component_uuid": self._get_parent(link.source).uuid, "target_component": self._get_parent(link.target).name, "target_component_uuid": self._get_parent(link.target).uuid} for link in p.links]
                             } for p in obj.physical_ports],
                     "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                     "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                     "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
                     "realized_components": [{"name": rc.name, "uuid": rc.uuid} for rc in obj.realized_components] if self.realized_refs else []

                }
                # Add referenced objects for expansion
                self._track_referenced_objects(obj)

                # Render the template
                template = _ENV.from_string(node_component_template)
                data["description"] = sanitize_description_images(data["description"], img_dir)
                self.yaml_content = self.yaml_content + template.render(data)
                self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            
                
               
        elif obj.__class__.__name__  ==  "PhysicalComponent" and obj.nature  ==  "BEHAVIOR":
                data = {
                "type" : obj.__class__.__name__,
                "parent_uuid": obj.parent.uuid if obj.parent else None,
                "name": obj.name,
                "uuid" : obj.uuid,
                "is_human":obj.is_human,
                "is_actor":obj.is_actor,
                "description" :self._get_description(obj),
                "components" : [{"name": c.name , "uuid": c.uuid} for c in getattr(obj, "related_components" if hasattr(type(obj), "related_components") else "components")],
                "allocated_functions": [{"name": f.name , "uuid": f.uuid} for f in obj.allocated_functions],
                "ports": [{
                    "name": p.name,
                    "uuid": p.uuid,
                    "description": self._get_description(p),
                    "exchanges": [{"name": e.name, "uuid": e.uuid, "description": self._get_description(e),"source_component": self._get_parent(e.source).name, "source_component_uuid": self._get_parent(e.source).uuid, "target_component": self._get_parent(e.target).name, "target_component_uuid": self._get_parent(e.target).uuid} for e in getattr(p, 'exchanges', [])]
                         } for p in obj.ports],
                 "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                 "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                 "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
                 "realized_components": [{"name": rc.name, "uuid": rc.uuid} for rc in obj.realized_components] if self.realized_refs else []
                }

                # Add referenced objects for expansion
                self._track_referenced_objects(obj)

                # Render the template
                template = _ENV.from_string(logical_component_template)
                data["description"] = sanitize_description_images(data["description"], img_dir)
                self.yaml_content = self.yaml_content + template.render(data)
                self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"



        elif obj.__class__.__name__  ==  "FunctionInputPort" or obj.__class__.__name__  ==  "FunctionOutputPort"  or obj.__class__.__name__  ==  "PhysicalPort" or obj.__class__.__name__  ==  "ComponentPort": 

                data = {
                "type" : obj.__class__.__name__,
                "parent_name": self._get_parent(obj).name if self._get_parent(obj) else None,
                "parent_uuid": self._get_parent(obj).uuid if self._get_parent(obj) else None,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
                }
        
                # Add referenced objects for expansion
                self._track_referenced_objects(obj)
        
                # Render the template
                template = _ENV.from_string(port_template)
                data["description"] = sanitize_description_images(data["description"], img_dir)
                self.yaml_content = self.yaml_content + template.render(data)
                self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            

                
        elif obj.__class__.__name__ ==  "StringPropertyValue"  or obj.__class__.__name__ ==  "FloatPropertyValue" or obj.__class__.__name__ ==  "IntegerPropertyValue":    
            data = {
                "type" : obj.__class__.__name__,
                "parent_uuid": obj.parent.uuid if obj.parent else None,
                "name": obj.name,
                "uuid" : obj.uuid,
                "value" : obj.value,
                "description" :self._get_description(obj),
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid ,"value": pv.value } for apv in obj.applied_property_values],
                "property_values": [{"name": pv.name, "uuid": pv.uuid , "value": pv.value} for pv in obj.property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(property_value_template)
            #print(template)
            #print(data)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content +  template.render(data)
            
          
            

        elif obj.__class__.__name__ ==  "PropertyValueGroup" :    
            data = {
                "type" : obj.__class__.__name__,
                "parent_uuid": obj.parent.uuid if obj.parent else None,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "property_value_groups": [{"name": pvg.name, "uuid": pvg.uuid} for pvg in obj.property_value_groups],
                "property_values": [{"name": pv.name, "uuid": pv.uuid} for pv in obj.property_values],
               
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(property_value_group_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            
            
        elif obj.__class__.__name__ ==  "StateMachine" :   
            data = {
                "type" : obj.__class__.__name__,
                "parent_uuid": obj.parent.uuid if obj.parent else None,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "regions": [{
                    "name": region.name,
                    "uuid": region.uuid,
                    "description": region.description,
                    "states": [{"name": s.name, "uuid": s.uuid, "description": s.description} 
                        for s in getattr(region, 'states', [])],      
                    "transitions": [{"name": t.name, "uuid": t.uuid, "description": t.description} 
                               for t in getattr(region, 'transitions', [])],
                
                    } for region in obj.regions],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "property_value_groups": [{"name": pvg.name, "uuid": pvg.uuid} for pvg in obj.property_value_groups],
                "property_values": [{"name": pv.name, "uuid": pv.uuid} for pv in obj.property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(state_machine_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)

        elif obj.__class__.__name__ ==  "State" :  
            data = {
                "type" : obj.__class__.__name__,
                "parent_uuid": obj.parent.uuid if obj.parent else None,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "outgoing_transitions": [{"name": self._safe_name(og), "uuid": og.uuid} for og in obj.outgoing_transitions],
                "incoming_transitions": [{"name": self._safe_name(inc), "uuid": inc.uuid} for inc in obj.incoming_transitions],
                "do_activity": [{"name": self._safe_name(da), "uuid": da.uuid} for da in obj.do_activity],
                "exits": [{"name": self._safe_name(ex), "uuid": ex.uuid} for ex in getattr(obj, "exit" if hasattr(type(obj), "exit") else "exits")],
                "entries": [{"name": self._safe_name(en), "uuid": en.uuid} for en in getattr(obj, "entry" if hasattr(type(obj), "entry") else "entries")],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "property_value_groups": [{"name": pvg.name, "uuid": pvg.uuid} for pvg in obj.property_value_groups],
                "property_values": [{"name": pv.name, "uuid": pv.uuid} for pv in obj.property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid,"value": cons.value} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(state_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)           
        elif obj.__class__.__name__ ==  "InitialPseudoState" :    
            data = {
                "type" : obj.__class__.__name__,
                "parent_uuid": obj.parent.uuid if obj.parent else None,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "outgoing_transitions": [{"name": og.name, "uuid": og.uuid} for og in obj.outgoing_transitions],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "property_value_groups": [{"name": pvg.name, "uuid": pvg.uuid} for pvg in obj.property_value_groups],
                "property_values": [{"name": pv.name, "uuid": pv.uuid} for pv in obj.property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid,"value": cons.value} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(psusdo_state_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)           

        
        elif obj.__class__.__name__ ==  "StateTransition" :    
            data = {
                "type" : obj.__class__.__name__,
                "parent_uuid": obj.parent.uuid if obj.parent else None,
                "name": self._safe_name(obj),
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "source" :obj.source,
                "triggers": [{"name": self._safe_name(t), "uuid": t.uuid} for t in obj.triggers],
                "effects": [{"name": self._safe_name(ef), "uuid": ef.uuid} for ef in getattr(obj, "effect" if hasattr(type(obj), "effect") else "effects")],
                "source_name":  obj.source.name,
                "source_uuid":  obj.source.uuid,
                "dest_name":  getattr(obj, "target" if hasattr(type(obj), "target") else "destination").name,
                "dest_uuid":  getattr(obj, "target" if hasattr(type(obj), "target") else "destination").uuid,
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "property_value_groups": [{"name": pvg.name, "uuid": pvg.uuid} for pvg in obj.property_value_groups],
                "property_values": [{"name": pv.name, "uuid": pv.uuid} for pv in obj.property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(transition_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)           
                      
        elif obj.__class__.__name__ ==  "ExchangeItem" :   
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "elements": [{"name": e.name, "uuid": e.uuid} for e in obj.elements],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "property_value_groups": [{"name": pvg.name, "uuid": pvg.uuid} for pvg in obj.property_value_groups],
                "property_values": [{"name": pv.name, "uuid": pv.uuid} for pv in obj.property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(exchangeitem_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)    
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            

        elif obj.__class__.__name__ ==  "ExchangeItemElement" :
            _abstract_type = getattr(obj, "type" if hasattr(type(obj), "type") else "abstract_type")
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid" : obj.uuid,
                "description" :self._get_description(obj),
                "abstract_type_name" : _abstract_type.name if _abstract_type else None,
                "abstract_type_uuid" : _abstract_type.uuid if _abstract_type else None,
                "kind": getattr(getattr(obj, "kind", None), "name", None),
                "direction": getattr(getattr(obj, "direction", None), "name", None),
                "is_composite": getattr(obj, "is_composite", None),
                "min_card": _cardinality_value(obj, "min_card"),
                "max_card": _cardinality_value(obj, "max_card"),
                "referenced_properties": [{"name": rp.name, "uuid": rp.uuid} for rp in getattr(obj, "referenced_properties", [])],
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "property_value_groups": [{"name": pvg.name, "uuid": pvg.uuid} for pvg in obj.property_value_groups],
                "property_values": [{"name": pv.name, "uuid": pv.uuid} for pv in obj.property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints]
            }
    
            # Add referenced objects for expansion
            self._track_referenced_objects(obj)
    
            # Render the template
            template = _ENV.from_string(exchangeitemelement_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)     
   
        elif obj.__class__.__name__ ==  "Traceability_Artifact" :   
            #print("This is a Pub4C Artifact",obj)   
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "uuid":obj.uuid,
                "url" :obj.url,
                "identifier" :obj.identifier,
                # Links whose type id matched no ownedLinkTypes entry carry
                # link_type=None from _load_data, and reading .name on that
                # raised here -- at render time, well away from the cause. Such
                # a link has no name to show, so it is left out rather than
                # rendered as a blank one (cousin_back_log/note-0135).
                "artifact_links": [
                    {"name": link.link_type.name, "model_element_uuid": link.model_element_uuid}
                    for link in obj.artifact_links if link.link_type is not None
                ],
            }
            # Render the template
            template = _ENV.from_string( Traceability_artifact)
            self.yaml_content = self.yaml_content + template.render(data)
            

        elif obj.__class__.__name__ in DIAGRAM_CLASS_NAMES:

            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "description" :self._get_description(obj),
                "uuid":obj.uuid,
                "nodes":obj.nodes              
            }
            # Render the template
            self._track_referenced_objects(obj)
            template = _ENV.from_string(diagram)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)     

        elif obj.__class__.__name__ ==  "Part" : 
            #print("printing Part:",obj)
            #print("printing Part type:",obj.type)
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "description" :self._get_description(obj),
                "uuid":obj.uuid,
                "type_name":obj.type.name,
                "type_uuid":obj.type.uuid

                
            }
            # Render the template
            self._track_referenced_objects(obj)
            template = _ENV.from_string(part)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)                     

        elif obj.__class__.__name__ ==  "Requirement" : 
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,
                "long_name": obj.long_name,
                "prefix": obj.prefix,
                "chapter_name" : obj.chapter_name,    
                "text" : obj.text,
                "plain_text": plain_text_of(obj.text),
                "uuid": obj.uuid,
                "type_name": obj.type.long_name if obj.type else "None",
                "type_uuid": obj.type.uuid if obj.type else "None",
                "relations": [{"name": r.name , "uuid": r.uuid} for r in obj.relations]            
            }
            # Render the template
            self._track_referenced_objects(obj)
            template = _ENV.from_string(Requirement_template)
            data["text"] = sanitize_description_images(data["text"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)
            self.yaml_content += "\n" + self.generate_teamcenter_yaml_snippet(obj.uuid, indent="      ") + "\n"
            
            
        elif obj.__class__.__name__ ==  "CapellaOutgoingRelation" : 
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name,  
                "long_name": obj.long_name,   
                "description" :self._get_description(obj),
                "uuid":obj.uuid,
                "source_name":  obj.source.long_name,
                "source_uuid":  obj.source.uuid,
                "target_name":  obj.target.name,
                "target_uuid":  obj.target.uuid,
                "type_name": obj.type.long_name if obj.type else "None",
                "type_uuid": obj.type.uuid if obj.type else "None",
            }
            # Render the template
            self._track_referenced_objects(obj)
            template = _ENV.from_string(CapellaOutgoingRelation_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)

        elif obj.__class__.__name__ == "Property":
            _prop_type = getattr(obj, "type", None)
            _assoc = getattr(obj, "association", None)
            data = {
                "type": obj.__class__.__name__,
                "name": obj.name,
                "uuid": obj.uuid,
                "description": self._get_description(obj),
                "type_name": _prop_type.name if _prop_type else None,
                "type_uuid": _prop_type.uuid if _prop_type else None,
                "min_card": _cardinality_value(obj, "min_card"),
                "max_card": _cardinality_value(obj, "max_card"),
                "aggregation_kind": getattr(getattr(obj, "aggregation_kind", None), "name", None),
                "is_derived": getattr(obj, "is_derived", None),
                "is_read_only": getattr(obj, "is_read_only", None),
                "is_part_of_key": getattr(obj, "is_part_of_key", None),
                "association_name": _assoc.name if _assoc else None,
                "association_uuid": _assoc.uuid if _assoc else None,
            }
            self._track_referenced_objects(obj)
            template = _ENV.from_string(property_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)

        elif obj.__class__.__name__ == "Class":
            _super = getattr(obj, "super", None)
            _properties = []
            for p in getattr(obj, "owned_properties", []):
                _ptype = getattr(p, "type", None)
                _properties.append({
                    "name": p.name,
                    "uuid": p.uuid,
                    "type_name": _ptype.name if _ptype else None,
                    "type_uuid": _ptype.uuid if _ptype else None,
                })
            data = {
                "type": obj.__class__.__name__,
                "name": obj.name,
                "uuid": obj.uuid,
                "description": self._get_description(obj),
                "is_primitive": getattr(obj, "is_primitive", None),
                "super_name": _super.name if _super else None,
                "super_uuid": _super.uuid if _super else None,
                "properties": _properties,
                "applied_property_value_groups": [{"name": apvg.name, "uuid": apvg.uuid} for apvg in obj.applied_property_value_groups],
                "applied_property_values": [{"name": apv.name, "uuid": apv.uuid} for apv in obj.applied_property_values],
                "constraints": [{"name": cons.name, "uuid": cons.uuid} for cons in obj.constraints],
            }
            self._track_referenced_objects(obj)
            template = _ENV.from_string(class_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)

        elif obj.__class__.__name__ == "Association":
            _members = []
            for end in getattr(obj, "roles", []):
                _etype = getattr(end, "type", None)
                _members.append({
                    "name": end.name,
                    "uuid": end.uuid,
                    "type_name": _etype.name if _etype else None,
                    "type_uuid": _etype.uuid if _etype else None,
                })
            data = {
                "type": obj.__class__.__name__,
                "name": obj.name,
                "uuid": obj.uuid,
                "description": self._get_description(obj),
                "members": _members,
            }
            self._track_referenced_objects(obj)
            template = _ENV.from_string(association_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)

        else :
            #print(obj.name, "is be formatted with default properties, its type", obj.__class__.__name__," is not supported with tailored processing.")
           # print(obj)
            _has_name = any(c.__name__ == "AbstractNamedElement" for c in type(obj).__mro__)
            data = {
                "type" : obj.__class__.__name__,
                "name": obj.name if _has_name else None,
                "uuid":  getattr(obj, "uuid", None),  # Safe access to uuid
                "description" : getattr(obj, "description", None),  # Safe access to description
                "applied_property_value_groups": [
                    {"name": getattr(apvg, "name", None), "uuid": getattr(apvg, "uuid", None)}
                    for apvg in getattr(obj, "applied_property_value_groups", [])
                ],
                "applied_property_values": [
                    {"name": getattr(apv, "name", None), "uuid": getattr(apv, "uuid", None)}
                    for apv in getattr(obj, "applied_property_values", [])
                ],
                "constraints": [
                    {"name": getattr(cons, "name", None), "uuid": getattr(cons, "uuid", None)}
                    for cons in getattr(obj, "constraints", [])
                ]
            }
            # Render the template
            template = _ENV.from_string(default_template)
            data["description"] = sanitize_description_images(data["description"], img_dir)
            self.yaml_content = self.yaml_content + template.render(data)

        
    


