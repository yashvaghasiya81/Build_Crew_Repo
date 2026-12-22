<#-- Shows the company's own logo next to its name: resources/img/logos/<realm name>.svg.
     A company without that file gets the neutral img/company.svg underneath. -->
<#macro content>
<style>
  #kc-header-wrapper::before {
    background-image: url("${url.resourcesPath}/img/logos/${((realm.name)!'none')?url('UTF-8')}.svg"), url("${url.resourcesPath}/img/company.svg");
  }
</style>
</#macro>
